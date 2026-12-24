// Helpers for the two shapes RIPE Atlas uses for probe status.
export const probeStatusId = (status) => (status && typeof status === "object" ? status.id : status) ?? null;

const NAMES = { 0: "Never connected", 1: "Connected", 2: "Disconnected", 3: "Abandoned" };
export function probeStatusName(status) {
  if (status && typeof status === "object" && status.name) return status.name;
  return NAMES[probeStatusId(status)] ?? "Unknown";
}

export function probeCsvRecord(probe) {
  return { ...probe, status: probeStatusName(probe.status), status_id: probeStatusId(probe.status) };
}