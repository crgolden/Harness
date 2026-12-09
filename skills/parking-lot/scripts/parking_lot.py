import os
import sys


def main() -> None:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, os.pardir, os.pardir))
    from harness.entries import parking_lot_parking_lot

    sys.exit(parking_lot_parking_lot.main(sys.argv[1:]))


main()
