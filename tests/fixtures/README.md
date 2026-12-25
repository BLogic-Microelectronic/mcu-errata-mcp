# Test fixtures

Everything under this directory is **fake**. The vendor "acme", its parts, revision
codes, documents and URLs are invented for tests and describe no real chip.
Never copy these values into `data/`.

`projects/` holds small, invented firmware project folders for `check_project`
(tests/query/test_check_project.py): STM32CubeMX `.ioc` files, `platformio.ini`,
ESP-IDF `sdkconfig` files and Zephyr `prj.conf` folders, two or more of each, and
one folder in no supported format. They name real chips only so that the chip
lookup has something to find; their settings are not taken from any real project.
