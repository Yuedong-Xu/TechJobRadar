# One image for the four Lambdas (techjobradar/aws/handlers.py). Each function picks its
# handler with the image's CMD override, such as techjobradar.aws.handlers.load.
# Built for arm64 (Graviton), which Lambda bills about 20% cheaper than x86. Build it with
# `make image`; the build context is the repo root, filtered by .dockerignore.

# AWS's Lambda base image: the Python runtime plus the Runtime Interface Emulator for local
# tests (docs/aws-setup.md).
FROM public.ecr.aws/lambda/python:3.13

# Lambda runs code from LAMBDA_TASK_ROOT (/var/task). Installing there puts the package at
# /var/task/techjobradar, so sql/migrations sits where techjobradar/db/migrate.py looks.
COPY pyproject.toml ${LAMBDA_TASK_ROOT}/
COPY techjobradar ${LAMBDA_TASK_ROOT}/src/techjobradar
COPY sql ${LAMBDA_TASK_ROOT}/sql
RUN cp ${LAMBDA_TASK_ROOT}/pyproject.toml ${LAMBDA_TASK_ROOT}/src/ \
    && pip install --no-cache-dir --target ${LAMBDA_TASK_ROOT} ${LAMBDA_TASK_ROOT}/src \
    && rm -rf ${LAMBDA_TASK_ROOT}/src

CMD ["techjobradar.aws.handlers.fetch"]
