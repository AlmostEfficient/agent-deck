#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
swiftc -O -o deck-type deck-type.swift
codesign -s - -i com.raza.deck-type deck-type
