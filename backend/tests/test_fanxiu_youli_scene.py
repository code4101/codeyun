from backend.core.fanxiu.data_annotation.tasks.youli import DailyYouliTaskMixin


def test_youli_home_accepts_observed_title_noise_with_menu_and_region() -> None:
    task = DailyYouliTaskMixin()

    assert task._daily_youli_text_is_home("修2仙传北寒仙域四盟仙区道祖游历逸闻")
    assert not task._daily_youli_text_is_home("修2仙传北寒仙域四盟仙区道祖")
    assert not task._daily_youli_text_is_home("修2仙传北寒仙域四盟仙区道祖游历逸闻幻境")
