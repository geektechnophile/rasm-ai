from common.service import not_built_app, run


def create_app():
    return not_built_app("voice", sprint=3)


if __name__ == "__main__":
    run("voice.__main__:create_app")
