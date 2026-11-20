"""Daily, encrypted transfer of one terminal's WeChat Pay notifications into Freebill."""

import argparse
import base64
import ctypes
from ctypes import wintypes
from datetime import date
import json
import os
from pathlib import Path
import sys

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from filelock import FileLock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
MAX_BATCH = 8 * 1024 * 1024


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(content)
    temp.replace(path)


def read(path, default):
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return default


def oaep():
    return padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=b"wechat-freebill-v1")


def dpapi(data, protect):
    """The receiver key can only be opened by the scheduled Windows user."""
    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("pointer", ctypes.c_void_p)]

    storage = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(storage))
    result = Blob()
    crypt = ctypes.windll.crypt32
    operation = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(result.pointer, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.pointer))


def receiver_key(path):
    return serialization.load_pem_private_key(dpapi(path.read_bytes(), protect=False), password=None)


def init_receiver(folder):
    path = folder / "receiver.dpapi"
    if not path.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
        write(path, dpapi(pem, protect=True))
    key = receiver_key(path)
    return {"public_key": key.public_key().public_bytes(serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo).decode("ascii")}


def batch_path(folder, sequence):
    return folder / f"{sequence:012d}.pay"


def publish(config, folder, today):
    os.environ["WECHAT_CONTACT_DB"] = str(Path(config["storage"]) / "contact" / "contact.db")
    sys.path.insert(0, config["provider_source"])
    from backend.core.freebill.wechat_local_db import parse_wechat_local_increment
    from pyxllib.autogui.wechat_accounts import get_account_storage

    state_path = folder / "source.json"
    journal_path = folder / "pending.json"
    outbox = Path(config["outbox"])

    def flush(journal):
        next_state = journal["state"]
        sequence = next_state["sequence"]
        envelope = journal.get("envelope")
        if envelope is not None:
            published = batch_path(outbox, sequence)
            if published.exists() and published.read_bytes() != encode(envelope):
                raise ValueError("Batch sequence already contains different data")
            write(published, encode(envelope))
        write(state_path, encode(next_state))
        journal_path.unlink()
        return {"status": "published", "sequence": sequence, "parsed": next_state["parsed"]}

    pending = read(journal_path, None)
    if pending is not None:
        return flush(pending)
    state = read(state_path, {"sequence": 0, "checkpoint": {}})
    if state.get("attempt_date") == today:
        return {"status": "already_attempted_today", "sequence": state["sequence"]}
    storage = get_account_storage(config["account"])
    if Path(storage.root).resolve() != Path(config["storage"]).resolve():
        raise ValueError("Configured WeChat archive does not belong to the selected account")
    state["attempt_date"] = today
    write(state_path, encode(state))
    storage.sync_from_live(export_media=False)
    get_account_storage(config["account"])
    snapshot, checkpoint = parse_wechat_local_increment(storage.root, state["checkpoint"], include_chat_transfers=False)
    records = snapshot["records"]
    sequence = state["sequence"] + bool(records)
    next_state = {**state, "sequence": sequence, "checkpoint": checkpoint, "parsed": len(records)}
    envelope = None
    if records:
        public_key = serialization.load_pem_public_key(config["receiver_public_key"].encode("ascii"))
        secret = Fernet.generate_key()
        ciphertext = Fernet(secret).encrypt(encode({"format": snapshot["format"], "sequence": sequence,
            "stream": config["stream"], "records": records}))
        envelope = {"key": base64.b64encode(public_key.encrypt(secret, oaep())).decode("ascii"),
                    "ciphertext": ciphertext.decode("ascii")}
        if len(encode(envelope)) > MAX_BATCH:
            raise ValueError("Batch exceeds transfer size limit")
    journal = {"state": next_state, "envelope": envelope}
    write(journal_path, encode(journal))
    return flush(journal)


def receive(config, folder, today):
    from backend.core.freebill.core import archive_freebill_raw_bytes, get_freebill_work_dir, import_bill_records
    from backend.core.freebill.wechat_local_db import parse_wechat_local_snapshot_bytes
    from lingnet.config import ConfigStore
    from lingnet.errors import PeerError
    from lingnet.peers import PeerClient

    state_path = folder / "destination.json"
    state = read(state_path, {"sequence": 0})
    if state.get("attempt_date") == today:
        return {"status": "already_attempted_today", "sequence": state["sequence"]}
    if get_freebill_work_dir().resolve() != Path(config["freebill"]).resolve():
        raise ValueError("Freebill data directory differs from the configured destination")
    peer = ConfigStore(Path(config["lingnet_config"])).peer(config["peer"])
    if peer["url"].rstrip("/") != config["peer_url"].rstrip("/") or not peer["url"].startswith("https://"):
        raise ValueError("RMI HTTPS peer does not match this job's configuration")
    client = PeerClient(peer["url"], peer["token"])
    private = receiver_key(folder / "receiver.dpapi")
    outbox = Path(config["outbox"])
    counts = dict.fromkeys(("processed", "inserted", "updated", "skipped"), 0)
    state["attempt_date"] = today
    write(state_path, encode(state))
    for sequence in range(state["sequence"] + 1, state["sequence"] + 32):
        path = str(batch_path(outbox, sequence))
        try:
            stat = client.request("GET", "/files/stat", params={"path": path})
        except PeerError as exc:
            if exc.status == 404:
                break
            raise
        size = stat["size"]
        if not 0 < size <= MAX_BATCH:
            raise ValueError("Invalid encrypted batch size")
        raw = b"".join(client.raw("GET", "/files/read", params={"path": path, "offset": offset,
            "length": min(1024 * 1024, size - offset)}) for offset in range(0, size, 1024 * 1024))
        if len(raw) != size:
            raise ValueError("Incomplete encrypted batch")
        envelope = json.loads(raw)
        key = private.decrypt(base64.b64decode(envelope["key"], validate=True), oaep())
        payload = Fernet(key).decrypt(envelope["ciphertext"].encode("ascii"))
        identity = json.loads(payload)
        if (identity.get("sequence"), identity.get("stream")) != (sequence, config["stream"]):
            raise ValueError("Batch does not belong to this stream")
        records, snapshot_format = parse_wechat_local_snapshot_bytes(payload)
        if not records or any(r.get("source") != "微信" or not str(r.get("raw_sequence", "")).startswith("wechat-biz:")
                              or not r.get("trade_no") for r in records):
            raise ValueError("Batch contains records other than WeChat Pay notifications")
        filename = f"RMI 微信支付通知 {sequence}.json"
        result = import_bill_records(records, filename=filename)
        archive_freebill_raw_bytes(filename, payload, source="微信", note=snapshot_format, import_status="imported")
        counts = {key: counts[key] + result[key] for key in counts}
        state["sequence"] = sequence
        write(state_path, encode(state))
    return {"status": "imported", "sequence": state["sequence"], **counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "publish", "receive"])
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    folder = args.config.resolve().parent
    folder.mkdir(parents=True, exist_ok=True)
    with FileLock(str(folder / "daily.lock"), timeout=1):
        if args.action == "init":
            print(json.dumps(init_receiver(folder)))
            return
        config = read(args.config, None)
        if config is None:
            raise FileNotFoundError("Daily sync configuration is missing")
        if config.get("codeyun_data_dir"):
            os.environ["CODEYUN_DATA_DIR"] = config["codeyun_data_dir"]
        today = date.today().isoformat()
        try:
            result = (publish if args.action == "publish" else receive)(config, folder, today)
        except Exception as exc:
            write(folder / "last-run.json", encode({"date": today, "status": "error", "error_type": type(exc).__name__}))
            raise
        if result["status"] != "already_attempted_today":
            write(folder / "last-run.json", encode({"date": today, **result}))
        print(json.dumps(result))


if __name__ == "__main__":
    main()
