/** Object storage is the only storage, so a graph edited by its owner alone must
 * look like an ordinary file: the presence panel and lock labels appear only when
 * someone else is connected, or when the connection itself needs attention. */
type PresencePeer = { id: string; name: string; color: string; selection?: string[]; detailsOf?: string | null };
/** Other peers' marks per object: who selected it and who has its body open. Empty when alone. */
export function peerMarks(peers: PresencePeer[], peerId: string) {
  const marks = new Map<string, { peer: PresencePeer; writing: boolean }[]>();
  const add = (id: string, peer: PresencePeer, writing: boolean) => {
    const list = marks.get(id) ?? []; const known = list.find(item => item.peer.id === peer.id);
    if (known) known.writing ||= writing; else list.push({ peer, writing }); marks.set(id, list);
  };
  for (const peer of peers) {
    if (peer.id === peerId) continue;
    for (const id of peer.selection ?? []) add(id, peer, false);
    if (peer.detailsOf) add(peer.detailsOf, peer, true);
  }
  return marks;
}
/** Names of other peers whose body tool shows `id`. */
export function bodyWriters(peers: PresencePeer[], peerId: string, id: string) {
  return [...new Set(peers.filter(peer => peer.id !== peerId && peer.detailsOf === id).map(peer => peer.name))];
}
export function collaborationPanelVisible(state: { peers: { id: string }[]; peerId: string; connected: boolean; blocked: boolean }) {
  if (state.blocked || !state.connected) return true;
  return state.peers.some(peer => peer.id !== state.peerId);
}
