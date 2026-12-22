// Pure presentation of the separate real CREATE projection. Not used by legacy panels.
export type TemuflowRealPublicationStatus = {
  state: "unknown" | "intake_rejected" | "accepted" | "preparing" | "blocked"
    | "awaiting_confirmation" | "create_rejected" | "create_confirmed";
  buyer_visibility: "unknown" | "not_proven";
  temu_reports_active: boolean;
  blockers: readonly string[];
};

const label: Record<TemuflowRealPublicationStatus["state"], string> = {
  unknown: "Outcome not confirmed — do not resend",
  intake_rejected: "TEMUFLOW did not accept the submission",
  accepted: "Accepted by TEMUFLOW — not sent to Temu",
  preparing: "TEMUFLOW is preparing the product",
  blocked: "TEMUFLOW validation blocked the operation",
  awaiting_confirmation: "Waiting for Temu CREATE confirmation",
  create_rejected: "Temu rejected CREATE",
  create_confirmed: "Temu CREATE confirmed",
};

export function describeTemuflowRealPublication(status: TemuflowRealPublicationStatus): {
  title: string;
  visibility: string;
  marketplaceDetail: string | null;
} {
  const knownState = Object.hasOwn(label, status.state);
  return {
    title: knownState ? label[status.state] : label.unknown,
    visibility: knownState && status.buyer_visibility === "not_proven"
      ? "Buyer visibility not proven"
      : "Buyer visibility unknown",
    marketplaceDetail: status.state === "create_confirmed" && status.buyer_visibility === "not_proven"
      && status.temu_reports_active === true ? "Temu reports the listing as active" : null,
  };
}
