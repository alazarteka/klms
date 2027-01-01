.PHONY: check loopback compare

OUT ?= build

# Everything that runs without a reference binary. Takes about 15 seconds.
check: loopback
	blood check
	blood lint
	blood test
	python3 -IB emulator/proxy_check.py $(OUT)/klms-loopback

loopback:
	mkdir -p $(OUT)
	blood build bin/loopback/main.blood -o $(OUT)/klms-loopback

# Runs every emulator case with two binaries: make compare REFERENCE=path/to/klms
compare: loopback
	python3 -IB emulator/compare.py $(REFERENCE) $(OUT)/klms-loopback
