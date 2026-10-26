"""Thin adapters around the running, logged-in official Baidu Netdisk client.

The official client performs every transfer.  This package only provides the
pieces CodeYun owns around it: a loopback health check of the official bridge,
local download-directory manifests, single-step collection of a finished
download into an explicit business directory, and a submission ledger that
prevents resubmitting a transfer whose outcome is still unknown.

百度网盘专用 GUI 入口（与凡修共用 devices.window_projection 窗口投影）：
使用 automation.NetdiskAutomation.native() 管理账号、GUI 租约与场景；
整包提交使用 download_dir / enqueue_dir，显式授权补下使用 redownload_dir；
会话 client.observe_transfers() 查看下载记录，restore_profile_size() 恢复配置尺寸。
场景、OCR 与点击实现在 asset_client.py / client.py，无需另用 computer-use。
连续提交整包无需等待前包传输完成；历史 submitted 不代表当前传输或完整落盘。
"""

from .bridge import ClientVersion, probe_client_version
from .ledger import TransferLedger, transfer_key
from .local_files import (
    CollectResult,
    DirCollectResult,
    FileFact,
    collect_download,
    collect_download_dir,
    describe_upload_tree,
    describe_upload_source,
    load_manifest,
    size_label_matches,
    snapshot_dir,
    validate_file_name,
    validate_remote_dir,
    write_manifest,
)

__all__ = [
    "ClientVersion",
    "CollectResult",
    "DirCollectResult",
    "FileFact",
    "TransferLedger",
    "collect_download",
    "collect_download_dir",
    "describe_upload_tree",
    "describe_upload_source",
    "load_manifest",
    "size_label_matches",
    "probe_client_version",
    "snapshot_dir",
    "transfer_key",
    "validate_file_name",
    "validate_remote_dir",
    "write_manifest",
]
