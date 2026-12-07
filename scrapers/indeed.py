import os
import re
import urllib.parse
from typing import Any, Dict, List, Set

from playwright.sync_api import sync_playwright
from rich.console import Console

from core.models import ApplicationRecord, ApplicationStatus, JobPosting
from .base import BaseScraper

console = Console()

CHROME_PATH = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
SESSION_DIR = os.path.abspath("browser_sessions/indeed")


class IndeedScraper(BaseScraper):
    BASE_URL = "https://in.indeed.com/jobs"

    def search_jobs(self, criteria: Dict[str, Any], limit: int = 15) -> List[JobPosting]:
        search_params = criteria.get("search_parameters", {})
        titles = search_params.get("job_titles", ["Python Developer"])
        locations = search_params.get("locations", ["Bangalore"])
        posted_days = search_params.get("posted_within_days", 7)

        found_jobs: List[JobPosting] = []
        seen_ids: Set[str] = set()
        os.makedirs(SESSION_DIR, exist_ok=True)
        headless = bool(self.config.get("automation", {}).get("headless", False))

        try:
            with sync_playwright() as p:
                context = p.chromium.launch_persistent_context(
                    SESSION_DIR,
                    headless=headless,
                    executable_path=CHROME_PATH if os.path.exists(CHROME_PATH) else None,
                    no_viewport=True,
                    args=["--disable-blink-features=AutomationControlled", "--start-maximized"],
                )
                page = context.pages[0] if context.pages else context.new_page()

                for title in titles[:4]:
                    if len(found_jobs) >= limit:
                        break
                    for loc in locations[:3]:
                        if len(found_jobs) >= limit:
                            break

                        params = {"q": title, "l": loc, "fromage": posted_days, "sc": "0kf:explvl(ENTRY_LEVEL);"}
                        url = f"{self.BASE_URL}?{urllib.parse.urlencode(params)}"
                        try:
                            page.goto(url, wait_until="domcontentloaded", timeout=20000)
                            page.wait_for_timeout(2500)

                            page_title = (page.title() or "").lower()
                            if any(k in page_title for k in ["blocked", "just a moment", "security check", "captcha"]):
                                console.print(
                                    "[yellow]Indeed India requested verification/login. "
                                    "Run 'python main.py login --platform indeed' to verify in your browser.[/yellow]"
                                )
                                context.close()
                                return found_jobs

                            cards = page.query_selector_all("div.job_seen_beacon")
                            for card in cards:
                                if len(found_jobs) >= limit:
                                    break

                                title_el = card.query_selector("h2.jobTitle a, a[data-jk]")
                                comp_el = card.query_selector("[data-testid='company-name'], span.companyName")
                                loc_el = card.query_selector("[data-testid='text-location'], div.companyLocation")
                                sal_el = card.query_selector(".salary-snippet-container, [data-testid='attribute_snippet_testid']")
                                snip_el = card.query_selector("div.job-snippet, [data-testid='belowJobSnippet']")

                                if not title_el:
                                    continue

                                job_title = (title_el.inner_text() or "").strip()
                                company = (comp_el.inner_text() or "").strip() if comp_el else "Unknown"
                                job_loc = (loc_el.inner_text() or "").strip() if loc_el else loc
                                sal_text = (sal_el.inner_text() or "").strip() if sal_el else ""
                                desc_text = (snip_el.inner_text() or "").strip() if snip_el else ""
                                if sal_text:
                                    desc_text = f"Salary: {sal_text}. {desc_text}".strip()

                                jk = title_el.get_attribute("data-jk") or ""
                                if not jk:
                                    href = title_el.get_attribute("href") or ""
                                    m = re.search(r"jk=([a-zA-Z0-9]+)", href)
                                    jk = m.group(1) if m else ""

                                job_id = f"in_{jk}" if jk else f"in_{abs(hash(job_title + company))}"
                                if job_id in seen_ids or self.db.job_exists(job_id):
                                    continue
                                seen_ids.add(job_id)

                                job_url = f"https://in.indeed.com/viewjob?jk={jk}" if jk else url
                                card_text = (card.inner_text() or "").lower()
                                emails = self.email_extractor.extract_emails(desc_text)

                                found_jobs.append(
                                    JobPosting(
                                        id=job_id,
                                        platform="indeed",
                                        title=job_title,
                                        company=company,
                                        location=job_loc,
                                        url=job_url,
                                        description=desc_text,
                                        easy_apply=("easily apply" in card_text),
                                        recruiter_emails=emails,
                                    )
                                )
                        except Exception as e:
                            console.print(f"[dim]Indeed search notice for {title} in {loc}: {e}[/dim]")

                context.close()
        except Exception as e:
            console.print(f"[yellow]Error during Indeed search: {e}[/yellow]")

        return found_jobs

    def apply_job(self, job: JobPosting, user_profile: Dict[str, Any]) -> bool:
        console.print(f"[bold blue]Processing Application for Indeed:[/bold blue] {job.title} at {job.company}")
        os.makedirs(SESSION_DIR, exist_ok=True)
        try:
            with sync_playwright() as p:
                context = p.chromium.launch_persistent_context(
                    SESSION_DIR,
                    headless=False,
                    executable_path=CHROME_PATH if os.path.exists(CHROME_PATH) else None,
                    no_viewport=True,
                    args=["--disable-blink-features=AutomationControlled", "--start-maximized"],
                )
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(job.url, wait_until="domcontentloaded", timeout=20000)
                page.wait_for_timeout(2500)

                page_title = (page.title() or "").lower()
                if any(k in page_title for k in ["blocked", "just a moment", "security check", "captcha"]):
                    self.db.record_application(
                        ApplicationRecord(
                            job_id=job.id,
                            platform="indeed",
                            company=job.company,
                            role_title=job.title,
                            job_url=job.url,
                            status=ApplicationStatus.REQUIRES_MANUAL,
                            notes="Indeed verification required — apply via dashboard link",
                        )
                    )
                    context.close()
                    return True

                body_text = (page.inner_text("body") or "").lower()
                if "you applied to this job" in body_text or "applied on" in body_text:
                    self.db.record_application(
                        ApplicationRecord(
                            job_id=job.id,
                            platform="indeed",
                            company=job.company,
                            role_title=job.title,
                            job_url=job.url,
                            status=ApplicationStatus.APPLIED_EASY,
                            notes="Already applied on Indeed",
                        )
                    )
                    context.close()
                    return True

                self.db.record_application(
                    ApplicationRecord(
                        job_id=job.id,
                        platform="indeed",
                        company=job.company,
                        role_title=job.title,
                        job_url=job.url,
                        status=ApplicationStatus.REQUIRES_MANUAL,
                        notes="Indeed job queued for manual/external completion in dashboard",
                    )
                )
                context.close()
                return True
        except Exception as e:
            console.print(f"[yellow]Error during Indeed apply for {job.company}: {e}[/yellow]")
            return False
