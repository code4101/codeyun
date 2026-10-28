"""Deterministic WeChat GUI executor: annotated scenes instead of Computer Use.

Same layering as the fanxiu automation, without any AI in the control loop::

    window.py   one account's native windows: pin, restore, fix size, capture, input
    match.py    pure pixel/OCR scoring of one annotated Shape against a frame
    assets.py   the WeChat asset tree (fanxiu JSON format) under data/wechat/vision
    context.py  WeChatContext(AutomationContext): scene recognition, shape
                locate/click, OCR text lookup, scene waits
    annotate.py CLI for capturing frames and registering annotated scenes

A "frame" is not one window: WeChat 4.x opens search results, image viewers and
chat-record viewers as separate top-level windows of the same process, so the
context observes every visible window of the pinned PID and recognizes scenes
per window. Completion of any business action is still proven by archive
readback in the caller, never by a click.
"""
