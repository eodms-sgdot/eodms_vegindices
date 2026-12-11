#!/bin/bash
podman tag localhost/vegcontainerwithpy:latest 411117364717.dkr.ecr.ca-central-1.amazonaws.com/eodms-sgdot/leafareaindex:latest
aws ecr get-login-password --region ca-central-1 | podman login --username AWS --password-stdin 411117364717.dkr.ecr.ca-central-1.amazonaws.com
podman push 411117364717.dkr.ecr.ca-central-1.amazonaws.com/eodms-sgdot/leafareaindex:latest
