"""Connectors: fetch raw data from each job-board API."""

from techjobradar.connectors.ashby import AshbyConnector
from techjobradar.connectors.base import Connector
from techjobradar.connectors.greenhouse import GreenhouseConnector
from techjobradar.connectors.lever import LeverConnector

# Every supported source by name, in the order discovery tries them.
CONNECTORS: dict[str, Connector] = {
    connector.source: connector
    for connector in (GreenhouseConnector(), LeverConnector(), AshbyConnector())
}
