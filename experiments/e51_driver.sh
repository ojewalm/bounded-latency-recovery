#!/bin/bash
# E51 driver: runs e51_adversarial.py over results/e51/jobs.txt with 3 workers.
cd "$(dirname "$0")"
export E51_SCRATCH=${E51_SCRATCH:-/tmp/e51}
cat ../results/e51/jobs.txt | xargs -P 3 -L 1 sh -c 'python3 e51_adversarial.py --index $0 --arch $1 >> ../results/e51/log_$1.txt 2>&1 || echo "FAIL $0 $1" >> ../results/e51/failures.txt'
