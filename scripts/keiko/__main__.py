import sys


def main(argv):
    if argv and argv[0] == "soak":
        from scripts.keiko.soak import main as soak_main

        return soak_main(argv[1:])

    if argv and argv[0] in ("docs", "yamldoc"):
        from scripts.keiko.yamldoc import main as docs_main

        return docs_main(argv[1:])

    if argv and argv[0] == "design":
        from scripts.keiko.designdoc import main as design_main

        return design_main(argv[1:])

    if argv and argv[0] == "style":
        from scripts.keiko.style import main as style_main

        return style_main(argv[1:])

    if argv and argv[0] == "testguard":
        from scripts.keiko.testguard.cli import main as testguard_main

        return testguard_main(argv[1:])

    if argv and argv[0] == "data":
        from scripts.keiko.data.cli import main as data_main

        return data_main(argv[1:])

    if argv and argv[0] == "birthdays":
        from scripts.keiko.birthdays.repair import main as repair_main

        rest = argv[1:]
        if rest and rest[0] == "repair":
            rest = rest[1:]
        return repair_main(rest)

    from scripts.keiko.logs.cli import main as logs_main

    return logs_main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
