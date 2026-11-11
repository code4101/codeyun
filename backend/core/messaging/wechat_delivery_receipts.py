"""Explicit negative provider receipts share the same contract as exceptions."""


def reject_negative_receipt(receipt):
    """Preserve legacy success shapes; never turn an explicit negative into success.

    Only committed=False proves non-submission. Unknown commitment must retain
    the existing readback/reconciliation policy rather than trigger a resend.
    """
    if isinstance(receipt, dict) and (receipt.get('ok') is False or receipt.get('verified') is False):
        error = RuntimeError(str(receipt.get('error') or receipt.get('reason') or '发送回执未确认成功')[:300])
        error.committed = receipt.get('committed') if type(receipt.get('committed')) is bool else None
        error.receipt = receipt
        if isinstance(receipt.get('diagnostics'), dict):
            error.diagnostics = receipt['diagnostics']
        raise error
    return receipt
