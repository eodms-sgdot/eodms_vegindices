#!/bin/bash
podman stop vegindices
podman rm vegindices
podman build -f Dockerfile.awsLambdaPyCopy -t vegcontainerwithpy
podman container create --name vegindices -p 9090:8080 vegcontainerwithpy lambda_function.lambda_handler
podman start vegindices
