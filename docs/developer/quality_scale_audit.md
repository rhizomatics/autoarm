---
tags:
  - developer
icon: material/checkbox-marked-outline
title: Home Assistant Quality Scale
description: Home Assistant's standard Quality Scale for integrations, and how AutoArm meets each one of its checks
---
# Home Assistant Quality Scale

Auto Arm is built to the [Home Assistant Integration Quality Scale](https://developers.home-assistant.io/docs/core/integration-quality-scale/), as far as a Marketplace integration can be. The status of each rule, with how it's met or why it doesn't apply, is kept in [`quality_scale.yaml`](https://github.com/rhizomatics/autoarm/blob/main/custom_components/autoarm/quality_scale.yaml), which is the one to keep up to date.

## Summary

Checked against the code and docs on 1 December 2026, for the 54 rules of Home Assistant 2026.11.

| Tier     | Done | Exempt | Todo | Total |
|----------|------|--------|------|-------|
| Bronze   | 16   | 4      | 0    | 20    |
| Silver   | 7    | 3      | 0    | 10    |
| Gold     | 14   | 7      | 0    | 21    |
| Platinum | 1    | 2      | 0    | 3     |

Every rule is met or doesn't apply, so Auto Arm is Platinum, self-assessed, as a Marketplace integration isn't reviewed by Home Assistant.

Most of the exemptions come from Auto Arm having no device or service of its own to connect to, discover or authenticate with, as it works with entities already in Home Assistant.
