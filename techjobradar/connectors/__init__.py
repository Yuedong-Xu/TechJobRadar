"""Connectors: fetch raw data from each job-board API."""

from techjobradar.connectors.ashby import AshbyConnector
from techjobradar.connectors.base import Connector
from techjobradar.connectors.greenhouse import GreenhouseConnector
from techjobradar.connectors.lever import LeverConnector
from techjobradar.connectors.simplify import SimplifyConnector
from techjobradar.connectors.workable import WorkableConnector

# The ATS job boards discovery probes, by name, in the order it tries them.
ATS_CONNECTORS: dict[str, Connector] = {
    connector.source: connector
    for connector in (
        GreenhouseConnector(),
        LeverConnector(),
        AshbyConnector(),
        WorkableConnector(),
    )
}

# Every source fetch and load read. simplify is a list of postings, not a board a company
# owns, so discovery never probes it: guessing "acme" there would only send useless requests.
CONNECTORS: dict[str, Connector] = {**ATS_CONNECTORS, "simplify": SimplifyConnector()}
