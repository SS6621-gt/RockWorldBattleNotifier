from battle_notifier.runtime import bootstrap_runtime


def main() -> None:
    if not bootstrap_runtime():
        return

    from battle_notifier.ui import launch_app

    launch_app()


if __name__ == "__main__":
    main()
