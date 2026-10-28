"""公开岗位情报的插件钩子（Local Job、后台任务定义与默认调度策略）。"""


def register_jobs():
    from . import local_jobs  # noqa: F401


def background_task_specs():
    from backend.core.jobs.scheduler import BackgroundTaskSpec

    from .scheduled import TASK_KEY, enqueue_scheduled_collection

    return (BackgroundTaskSpec(
        key=TASK_KEY, title="公开岗位每日采集", category="情报",
        description="按画像检索词抓取公开岗位（猎聘公开列表/公开 JSON-LD 页面），增量入库并评分；遵守画像抓取预算。",
        schedule_label="每天按画像时间（默认 09:00）", retry_label="失败后 30 分钟重试",
        action=enqueue_scheduled_collection,
        manual_warning="会使用本机共享 DP 浏览器打开一个后台标签页，完成后自动关闭。",
    ),)


def background_task_schedule_policies():
    from .scheduled import TASK_KEY, schedule_policy

    return {TASK_KEY: schedule_policy()}
