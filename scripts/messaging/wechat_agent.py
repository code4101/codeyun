"""Operate the account listener through its public business interface."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser('run', help='Run the account listener and direct workers')
    sub.add_parser('status', help='Read listener and chat health')
    doctor = sub.add_parser('doctor', help='Read-only checks of workers, accounts, routes and delivery')
    doctor.add_argument('--strict', action='store_true', help='Exit 1 when findings require attention')
    sub.add_parser('reload-when-idle', help='Drain direct workers and reload')
    recover = sub.add_parser('recover-group', help='Register a missed group from its archived self-join notice')
    recover.add_argument('--account-id', required=True)
    recover.add_argument('--chat-id', required=True)
    recover.add_argument('--join-local-id', required=True, type=int)
    poll = sub.add_parser("poll", help="Refresh without running agents; baseline does not replay history")
    poll.add_argument("--samples", type=int, default=1)
    task = sub.add_parser('task', help='Queue one extra robot turn for an archived message (工程追加一轮)')
    task.add_argument('--chat', required=True, help='chat id, e.g. 50525321029@chatroom')
    task.add_argument('--local-id', required=True, type=int, help='archived message used as the reply anchor')
    task.add_argument('--instruction', required=True, help='what this turn must do, passed to the model verbatim')
    task.add_argument('--account', default='wxid_gxgjjgft1oj722')
    task.add_argument('--requeue', action='store_true', help='reopen an anchor whose turn already finished')
    goal = sub.add_parser('goal', help='Manage a continuous goal for one chat (持续研发/推进)')
    goal.add_argument('--chat', required=True, help='chat id, e.g. 50525321029@chatroom')
    goal.add_argument('--account', default='wxid_gxgjjgft1oj722')
    goal.add_argument('--objective', help='set or replace the continuous objective')
    goal.add_argument('--next', default='', help='first concrete step for the next round')
    goal.add_argument('--interval', type=float, default=90, help='seconds between idle rounds')
    goal.add_argument('--max-rounds', type=int, default=10)
    goal.add_argument('--stop', action='store_true', help='stop the goal')
    watch = sub.add_parser('watch', help='Check one chat robot health; exit 1 when abnormal')
    watch.add_argument('--chat', required=True, help='chat id, e.g. 50525321029@chatroom')
    watch.add_argument('--account', default='wxid_gxgjjgft1oj722')
    watch.add_argument('--max-heartbeat-age', type=float, default=120)
    watch.add_argument('--max-turn-seconds', type=float, default=1800)
    args = parser.parse_args()
    ensure_attendance_engine_importable()
    import xlproject.loadenv  # All live account/environment access uses the project loader.
    from backend.core.messaging.wechat_agent import (
        WechatAgentService, load_config, wechat_agent_status, reload_wechat_agent_service_when_idle,
    )
    if args.command == 'doctor':
        from backend.core.messaging.wechat_agent_doctor import diagnose_wechat_agent
        report = diagnose_wechat_agent()
        print(json.dumps(report, ensure_ascii=False))
        if args.strict and not report['ok']:
            raise SystemExit(1)
    elif args.command == "status":
        print(json.dumps(wechat_agent_status(), ensure_ascii=False))
    elif args.command == 'reload-when-idle':
        result = reload_wechat_agent_service_when_idle()
        print(json.dumps({'reloaded': True, 'running': result['running']}, ensure_ascii=False))
    elif args.command == 'recover-group':
        from backend.core.messaging.wechat_group_registration import recover_group_registration
        service = WechatAgentService(load_config())
        result = recover_group_registration(service, args.account_id, args.chat_id, args.join_local_id)
        print(json.dumps({'created': result['created'], 'key': result['hook']['key']}, ensure_ascii=False))
    elif args.command == "poll":
        service = WechatAgentService(load_config())
        for _ in range(args.samples):
            print(json.dumps(service.poll_once(), ensure_ascii=False), flush=True)
        print(json.dumps(service.status(), ensure_ascii=False), flush=True)
    elif args.command == 'goal':
        from backend.core.messaging.wechat_agent import agent_root
        from backend.core.messaging.wechat_direct.config import find_chat
        from backend.core.messaging.wechat_direct.store import DirectStore, read_inbox
        chat = find_chat(args.account, args.chat)
        if chat is None:
            raise SystemExit('未找到启用的机器人')
        store = DirectStore(agent_root() / 'direct.sqlite')
        if args.stop:
            print(json.dumps(store.finish_goal(chat['key'], status='stopped', reason='operator') or {},
                             ensure_ascii=False))
        elif args.objective:
            events, _ = read_inbox(agent_root() / 'events.sqlite', args.account, args.chat, 0,
                                   recent=True, limit=30)
            anchor = next((e for e in reversed(events)
                           if e.get('sender_id') != args.account and e.get('local_id')), None)
            if anchor is None:
                raise SystemExit('归档中没有可锚定的用户消息')
            result = store.set_goal(chat['key'], objective=args.objective, next_instruction=args.next,
                                    max_rounds=args.max_rounds, interval_seconds=args.interval,
                                    anchor_local_id=int(anchor['local_id']), anchor_seq=int(anchor['seq']))
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(json.dumps(store.goal(chat['key']) or {}, ensure_ascii=False))
    elif args.command == 'watch':
        from backend.core.messaging.wechat_agent_doctor import diagnose_wechat_chat
        report = diagnose_wechat_chat(args.chat, account_id=args.account,
                                      max_heartbeat_age=args.max_heartbeat_age,
                                      max_turn_seconds=args.max_turn_seconds)
        print(json.dumps(report, ensure_ascii=False))
        if not report['ok']:
            raise SystemExit(1)
    elif args.command == 'task':
        from backend.core.messaging.wechat_agent import agent_root
        from backend.core.messaging.wechat_direct.config import find_chat
        from backend.core.messaging.wechat_direct.store import DirectStore, read_inbox
        chat = find_chat(args.account, args.chat)
        if chat is None:
            raise SystemExit('未找到启用的机器人')
        events, _commands = read_inbox(agent_root() / 'events.sqlite', args.account, args.chat,
                                       0, local_id=args.local_id, limit=2)
        if len(events) != 1:
            raise SystemExit('未找到唯一原消息')
        result = DirectStore(agent_root() / 'direct.sqlite').queue_manual_reply(
            chat['key'], events[0], instruction=args.instruction, requeue=args.requeue)
        print(json.dumps(result, ensure_ascii=False))
    else:
        config = load_config()
        if not config.get("enabled"):
            raise ValueError("Service disabled; configure --enabled first")
        service = WechatAgentService(config)
        started_at = time.time()
        try:
            service.start()
            print(json.dumps({"started": True}, ensure_ascii=False), flush=True)
            while not service.stop_event.wait(5):
                if service.store.get_meta('stop_requested', 0) >= started_at:
                    break
                # Observable heartbeat; no model call or group message for idle polls.
                service.publish_heartbeat()
        except KeyboardInterrupt:
            pass
        finally:
            service.stop()


if __name__ == "__main__":
    main()
