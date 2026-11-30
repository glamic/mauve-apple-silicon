# Mauve for Apple Silicon

An unofficial native ARM64 port of Mauve, a multiple genome alignment and visualization tool, for Apple Silicon Macs.

This project aims to preserve the usability of Mauve following the retirement of general-purpose Rosetta 2 support.

## Features

- Native Apple Silicon execution
- ARM64 progressiveMauve and mauveAligner
- Native Java-based graphical interface
- No Rosetta 2 required
- Standalone macOS application packaging (in development)

## Validation

A synthetic sequence alignment test involving a known 8-bp insertion has passed with zero mismatches. Genome alignment visualization has also been successfully tested.

This is an experimental community port. Further benchmarking against the original Intel version is required before routine scientific use.

## Acknowledgements

Based on the original Mauve software developed by Aaron Darling and contributors, with additional compatibility patches from the Bioconda community.

Original project: https://darlinglab.org/mauve/
