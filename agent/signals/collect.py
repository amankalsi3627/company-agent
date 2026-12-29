"""Collect every signal for one company. One source failing never stops the others."""

import httpx

from agent.companies import Company
from agent.models import Signal
from agent.signals.github import collect_github
from agent.signals.news import collect_news
from agent.signals.website import Browser, describe


class Collector:
    def __init__(self, browser: Browser, http: httpx.Client, github_token: str = ""):
        self.browser, self.http, self.github_token = browser, http, github_token

    def collect(self, company: Company) -> list[Signal]:
        try:
            signals, login = self.browser.collect(company.website)
        except Exception as error:  # e.g. the page crashed the browser tab
            login = None
            signals = [
                Signal(kind="website", status="failed", url=company.website, error=describe(error))
            ]
        for kind, get in (
            ("news", lambda: collect_news(company.name, self.http)),
            ("github", lambda: collect_github(login, self.http, self.github_token)),
        ):
            try:
                signals.append(get())
            except Exception as error:
                signals.append(Signal(kind=kind, status="failed", error=describe(error)))
        return signals
