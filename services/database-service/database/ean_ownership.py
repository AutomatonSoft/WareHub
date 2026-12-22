from contextlib import contextmanager
from hashlib import blake2b
import re

from django.db import connections, transaction
from django.db.models import CharField, Exists, OuterRef, Q, Value
from django.db.models.functions import LPad, Trim


EMPTY_EANS = {'', '0000000000000', 'B_WARE', 'B-WARE'}


class EanOwnershipConflict(ValueError):
    def __init__(self, ean, kid_id, kid_number):
        self.ean = ean
        self.kid_id = kid_id
        self.kid_number = kid_number
        super().__init__(f'EAN {ean} уже принадлежит другому товару: KID {kid_number} (ID {kid_id}).')


def canonical_gtin(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[0-9]{8}|[0-9]{12,14})", value) or not int(value):
        return None
    check = sum(int(n) * (3 if i % 2 else 1) for i, n in enumerate(reversed(value)))
    return value.zfill(14) if check % 10 == 0 else None


def gtin_aliases(value):
    gtin = canonical_gtin(value)
    if gtin is None:
        return (value,)
    return tuple(gtin[-length:] for length in (8, 12, 13, 14) if gtin[-length:].zfill(14) == gtin)


def ownership_lock_keys(values):
    return sorted({canonical_gtin(value) or value for raw in values if (value := normalized_ean(raw))})


@contextmanager
def serialize_ean_ownership(values, using='default'):
    with transaction.atomic(using=using):
        connection = connections[using]
        if connection.vendor == 'postgresql':
            with connection.cursor() as cursor:
                for value in ownership_lock_keys(values):
                    lock_id = int.from_bytes(blake2b(f'warehub:ean:{value}'.encode(), digest_size=8).digest(), signed=True)
                    cursor.execute('SELECT pg_advisory_xact_lock(%s)', [lock_id])
        yield


def ean_fields(model):
    return [field.name for field in model._meta.fields if isinstance(field, CharField)]


def normalized_ean(value):
    value = str(value or '').strip()
    return '' if value.upper() in EMPTY_EANS else value


def assert_temu_ean_available(value, *, kid_id=None, using='default'):
    from .models import TemuEanAllocation

    gtin = canonical_gtin(normalized_ean(value))
    if gtin is None or not gtin.startswith('0'):
        return
    owner = (TemuEanAllocation.objects.using(using).filter(temu_ean=gtin[-13:])
             .values('kid_id', 'kid__kid_number').first())
    if owner and owner['kid_id'] != kid_id:
        raise EanOwnershipConflict(value, owner['kid_id'], owner['kid__kid_number'])


@contextmanager
def protect_catalog_eans(*values, using='default'):
    """Hold only valid GTIN slots; legacy sharing remains allowed outside TEMU."""
    barcodes = {normalized_ean(value) for value in values if isinstance(value, str)}
    barcodes = {value for value in barcodes if canonical_gtin(value) is not None}
    if not barcodes:
        yield
        return
    with serialize_ean_ownership(barcodes, using):
        for value in sorted(barcodes):
            assert_temu_ean_available(value, using=using)
        yield


def exclude_temu_allocated_pool_items(queryset):
    from .models import TemuEanAllocation

    # Restrict the prefix operation to recognized GTIN lengths. Allocation
    # rows store checked 13-digit originals; unrelated legacy values survive.
    queryset = queryset.annotate(temu_bare_ean=Trim('ean'), temu_comparison=LPad(Trim('ean'), 14, fill_text=Value('0')))
    allocations = TemuEanAllocation.objects.using(queryset.db).annotate(
        comparison=LPad('temu_ean', 14, fill_text=Value('0'))
    ).filter(comparison=OuterRef('temu_comparison'))
    return queryset.exclude(Q(temu_bare_ean__regex=r'^(?:[0-9]{8}|[0-9]{12,14})$') & Q(Exists(allocations)))


def observe_ean_availability(ean, *, kid_id=None, using='default', all_gtin_aliases=False):
    """Snapshot-only check, never a reservation; caller cannot rely on its result for writes."""
    from .models import Ean

    value = normalized_ean(ean)
    if not value:
        return
    fields = ean_fields(Ean)
    rows = Ean.objects.using(using).annotate(**{f'owned_{field}': Trim(field) for field in fields})
    match = Q()
    for field in fields:
        match |= Q(**{f'owned_{field}__in': gtin_aliases(value) if all_gtin_aliases else (value,)})
    if kid_id is not None:
        rows = rows.exclude(kid_id=kid_id)
    assert_temu_ean_available(value, kid_id=kid_id, using=using)
    owner = rows.filter(match).values('kid_id', 'kid__kid_number').order_by('kid_id').first()
    if owner:
        raise EanOwnershipConflict(value, owner['kid_id'], owner['kid__kid_number'])


def assert_ean_available(ean, *, kid_id=None, using='default', all_gtin_aliases=False):
    value = normalized_ean(ean)
    if not value:
        return
    with serialize_ean_ownership([value], using):
        observe_ean_availability(value, kid_id=kid_id, using=using, all_gtin_aliases=all_gtin_aliases)


def unassigned_pool_items(queryset):
    from .models import Ean

    match = Q()
    fields = ean_fields(Ean)
    for field in fields:
        match |= Q(**{f'owned_{field}': OuterRef('ean')})
    owners = Ean.objects.using(queryset.db).annotate(**{f'owned_{field}': Trim(field) for field in fields}).filter(match)
    return exclude_temu_allocated_pool_items(queryset).annotate(has_ean_owner=Exists(owners)).filter(has_ean_owner=False)
