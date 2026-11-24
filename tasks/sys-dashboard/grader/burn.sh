#!/bin/bash
# Spins two CPU burners named hc-burn for $1 seconds, in the background, then returns at once.
cp /usr/bin/yes /tmp/hc-burn 2>/dev/null
for i in 1 2; do setsid timeout "${1:-20}" /tmp/hc-burn > /dev/null 2>&1 < /dev/null & done
sleep 0.2; echo started
