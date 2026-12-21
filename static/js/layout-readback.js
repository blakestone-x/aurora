// Revisions are authoritative only within one Engine instance. A page
// deliberately pins the first epoch rather than guessing restart ordering
// from request/response timing. Reloading establishes a new instance.
export function layoutReadbacks() {
  let epoch;
  let revision = -1;
  let restarted = false;
  return {
    observe(receipt) {
      if (restarted) return 'restart';
      if (typeof receipt?.epoch !== 'string' || !receipt.epoch
          || !Number.isSafeInteger(receipt.revision) || receipt.revision < 0) {
        throw new Error('layout readback receipt unavailable');
      }
      if (epoch !== undefined && epoch !== receipt.epoch) {
        restarted = true;
        return 'restarted';
      }
      if (receipt.revision < revision) return 'older';
      epoch = receipt.epoch;
      revision = receipt.revision;
      return 'accept';
    },
  };
}
