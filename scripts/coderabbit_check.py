"""Print the slowest of the given timings, to check that CodeRabbit reviews this fork."""

import sys


def slowest(timings: list[float]) -> float:
    return sorted(timings)[-1]


if __name__ == "__main__":
    print(slowest([float(arg) for arg in sys.argv[1:]]))
