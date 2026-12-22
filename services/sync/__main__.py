from common.service import not_built_app, run


def create_app():
    return not_built_app("sync", sprint=5)


if __name__ == "__main__":
    run("sync.__main__:create_app")
