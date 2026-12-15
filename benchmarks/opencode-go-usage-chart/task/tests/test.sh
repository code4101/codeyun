#!/bin/sh
# Harbor verifier: reward 1 when the generated chart page satisfies the contract.
mkdir -p /logs/verifier

if python3 /tests/check_output.py /task/output; then
  echo 1 > /logs/verifier/reward.txt
  exit 0
fi

echo 0 > /logs/verifier/reward.txt
exit 1
