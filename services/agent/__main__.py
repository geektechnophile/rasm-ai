from common.service import not_built_app, run


def create_app():
    return not_built_app("agent", sprint=4)


if __name__ == "__main__":
    run("agent.__main__:create_app")
