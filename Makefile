.PHONY: test clean

test:
	python3 -m pytest tb/test_runner.py -v

clean:
	rm -rf build
