.PHONY: check loopback compare tls-check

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

# Runs the real program, with its TLS, against stand-ins for both KAIST servers. Linux only.
tls-check:
	mkdir -p $(OUT)
	blood build bin/klms/main.blood -o $(OUT)/klms
	python3 -IB emulator/tls_check.py $(OUT)/klms

# Runs every emulator case with two binaries: make compare REFERENCE=path/to/klms
compare: loopback
	python3 -IB emulator/compare.py $(REFERENCE) $(OUT)/klms-loopback
