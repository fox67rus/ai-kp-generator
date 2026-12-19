from kp_generator.cli import main


def test_main_without_args_returns_zero() -> None:
    assert main([]) == 0
