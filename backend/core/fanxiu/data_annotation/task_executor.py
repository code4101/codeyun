"""Kernel-only gameplay mixins. Web control/recognition never imports this module.

BehaviorTreeSupport keeps the original method precedence ahead of task mixins.
Only explicit Kernel construction installs gameplay; no scheduler starts on import.
"""
from .behavior_tree_executor import BehaviorTreeSupport
from backend.core.fanxiu.data_annotation.tasks.daily_activity_list_sync import DailyActivityListSyncTaskMixin
from backend.core.fanxiu.data_annotation.tasks.daily_challenge import DailyChallengeTaskMixin
from backend.core.fanxiu.data_annotation.tasks.daily_redpacket import DailyRedpacketTaskMixin
from backend.core.fanxiu.data_annotation.tasks.daily_experience import DailyExperienceTaskMixin
from backend.core.fanxiu.data_annotation.tasks.daily_signin import DailySigninTaskMixin
from backend.core.fanxiu.data_annotation.tasks.daily_xuanhuang import DailyXuanhuangTaskMixin
from backend.core.fanxiu.data_annotation.tasks.daofa import DaofaTaskMixin
from backend.core.fanxiu.data_annotation.tasks.daozu_challenge import DaozuChallengeTaskMixin
from backend.core.fanxiu.data_annotation.tasks.daily_task_rewards import DailyTaskRewardsTaskMixin
from backend.core.fanxiu.data_annotation.tasks.daily_foundation import DailyFoundationTaskMixin
from backend.core.fanxiu.data_annotation.tasks.daily_resources import DailyResourceTaskMixin
from backend.core.fanxiu.data_annotation.tasks.gift_code import GiftCodeTaskMixin
from backend.core.fanxiu.data_annotation.tasks.jianling import JianlingTaskMixin
from backend.core.fanxiu.data_annotation.tasks.xianyan import XianyanTaskMixin
from backend.core.fanxiu.data_annotation.tasks.login_game import LoginGameTaskMixin
from backend.core.fanxiu.data_annotation.tasks.maintenance import MaintenanceTaskMixin
from backend.core.fanxiu.data_annotation.tasks.mail import MailTaskMixin
from backend.core.fanxiu.data_annotation.tasks.mail_claim_law import MailClaimLawTaskMixin
from backend.core.fanxiu.data_annotation.tasks.misc_actions import MiscActionTaskMixin
from backend.core.fanxiu.data_annotation.tasks.mozu import MozuTaskMixin
from backend.core.fanxiu.data_annotation.tasks.moyu_signup import MoyuSignupTaskMixin
from backend.core.fanxiu.data_annotation.tasks.moyu_challenge import MoyuChallengeTaskMixin
from backend.core.fanxiu.data_annotation.tasks.signup_misc import SignupMiscTaskMixin
from backend.core.fanxiu.data_annotation.tasks.xianfu import XianfuTaskMixin
from backend.core.fanxiu.data_annotation.tasks.yihuo import 日常异火任务Mixin
from backend.core.fanxiu.data_annotation.tasks.zhenxie import ZhenxieTaskMixin
from backend.core.fanxiu.data_annotation.tasks.xianqiao_trial import XianqiaoTrialTaskMixin
from backend.core.fanxiu.data_annotation.tasks.weekly_hanli import WeeklyHanliTaskMixin
from backend.core.fanxiu.data_annotation.tasks.weekly_wanxian import WeeklyWanxianTaskMixin
from backend.core.fanxiu.data_annotation.tasks.bubble_claim_pills import BubbleClaimPillsTaskMixin
from backend.core.fanxiu.data_annotation.tasks.bubble_hide import BubbleHideTaskMixin
from backend.core.fanxiu.data_annotation.tasks.bubble_lifecycle import BubbleLifecycleTaskMixin
from backend.core.fanxiu.data_annotation.tasks.weekly_shengzu import WeeklyShengzuTaskMixin
from backend.core.fanxiu.data_annotation.tasks.lingquan import LingquanTaskMixin
from backend.core.fanxiu.data_annotation.tasks.lingta_challenge import LingtaChallengeTaskMixin
from backend.core.fanxiu.data_annotation.tasks.prayer_daily_resource import PrayerDailyResourceTaskMixin
from backend.core.fanxiu.data_annotation.tasks.resource_rank_daily_gift import ResourceRankDailyGiftTaskMixin
from backend.core.fanxiu.data_annotation.tasks.dandao_task_rewards import DandaoTaskRewardsTaskMixin
from backend.core.fanxiu.data_annotation.tasks.yuanding_sansheng_run import YuandingSanshengRunMixin
from backend.core.fanxiu.data_annotation.tasks.xianshi_exchange import XianshiExchangeTaskMixin


class BehaviorTreeExecutor(
    BehaviorTreeSupport,
    MaintenanceTaskMixin,
    DaofaTaskMixin,
    DaozuChallengeTaskMixin,
    DailyTaskRewardsTaskMixin,
    MozuTaskMixin,
    ZhenxieTaskMixin,
    日常异火任务Mixin,
    JianlingTaskMixin,
    XianyanTaskMixin,
    LoginGameTaskMixin,
    DailyFoundationTaskMixin,
    DailyResourceTaskMixin,
    DailyActivityListSyncTaskMixin,
    DailyChallengeTaskMixin,
    DailyRedpacketTaskMixin,
    DailyExperienceTaskMixin,
    DailySigninTaskMixin,
    DailyXuanhuangTaskMixin,
    BubbleLifecycleTaskMixin,
    BubbleClaimPillsTaskMixin,
    BubbleHideTaskMixin,
    WeeklyHanliTaskMixin,
    WeeklyShengzuTaskMixin,
    WeeklyWanxianTaskMixin,
    LingquanTaskMixin,
    LingtaChallengeTaskMixin,
    XianqiaoTrialTaskMixin,
    XianfuTaskMixin,
    MoyuSignupTaskMixin,
    MoyuChallengeTaskMixin,
    SignupMiscTaskMixin,
    GiftCodeTaskMixin,
    MiscActionTaskMixin,
    MailTaskMixin,
    MailClaimLawTaskMixin,
    PrayerDailyResourceTaskMixin,
    ResourceRankDailyGiftTaskMixin,
    DandaoTaskRewardsTaskMixin,
    YuandingSanshengRunMixin,
    XianshiExchangeTaskMixin,
):
    supports_gameplay = True
