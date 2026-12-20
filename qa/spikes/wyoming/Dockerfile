# P10 S0a (L3): Wyoming spike image — throwaway, never deployed, never merged.
#
# Stage: docs/plans/LAPTOP-GUIDE.md §L3 (WYOMING-PLAN §9 S0a). The real protocol core is Mac-built
# (`MW1`); this image only proves the wire, the peer address, the caps and the publish story on
# the laptop. `wyoming==1.10.2` is the reference client (and the library used by client.py).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir wyoming==1.10.2

WORKDIR /app
COPY server.py client.py proxy_stub.py swap_cost.py /app/

# No default command: every run names its script explicitly (`docker run … wyoming-spike:local
# python -u /app/server.py`). An image must never start something by accident.
ENTRYPOINT []
CMD []
