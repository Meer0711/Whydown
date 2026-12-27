#!/usr/bin/env bash
# Records every story, three at a time. Takes about 50 minutes. Usage: ./record_all.sh <folder>
set -u; cd "$(dirname "$0")"; out=${1:-recordings}
go() { python record.py "$1" "$out/$1" --port "$2" --minutes "${3:-10}"; }
(go leaky-release 9100 & go bad-release 9200 & go stuck-emails 9300 & wait)
(go memory-leak 9100 & go slow-courier 9200 & go crash 9300 & wait)
(go two-problems 9100 & go busy-day 9200 & go healthy 9300 & wait)
go rush 9100
