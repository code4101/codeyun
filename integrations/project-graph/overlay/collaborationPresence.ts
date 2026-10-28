/** Object storage is the only storage, so a graph edited by its owner alone must
 * look like an ordinary file: the presence panel and lock labels appear only when
 * someone else is connected, or when the connection itself needs attention. */
export function collaborationPanelVisible(state: { peers: { id: string }[]; peerId: string; connected: boolean; blocked: boolean }) {
  if (state.blocked || !state.connected) return true;
  return state.peers.some(peer => peer.id !== state.peerId);
}
