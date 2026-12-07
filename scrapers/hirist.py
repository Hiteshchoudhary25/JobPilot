import json
import os
import re
import urllib.parse
from typing import Any, Dict, List, Set

import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from rich.console import Console

from core.models import ApplicationRecord, ApplicationStatus, JobPosting
from .base import BaseScraper

console = Console()

CHROME_PATH = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
SESSION_DIR = os.path.abspath("browser_sessions/hirist")


class HiristScraper(BaseScraper):
    API_URL = "https://gladiator.hirist.com/job/search"
    HEADERS = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Origin": "https://www.hirist.tech",
        "Referer": "https://www.hirist.tech/",
    }

    def _fetch_job_description(self, job_url: str) -> str:
        """Fetch full description text from Hirist job detail __NEXT_DATA__."""
        if not job_url:
            return ""
        try:
            resp = requests.get(job_url, headers={"User-Agent": self.HEADERS["User-Agent"]}, timeout=8)
            if resp.status_code != 200:
                return ""
            soup = BeautifulSoup(resp.text, "html.parser")
            nd = soup.find("script", id="__NEXT_DATA__")
            if not nd or not nd.string:
                return ""
            data = json.loads(nd.string)
            text_blob = json.dumps(data.get("props", {}).get("pageProps", {}))
            # Extract readable JD text if present
            jd_match = re.search(r'"(?:jobDescription|description)"\s*:\s*"((?:[^"\\]|\\.)*)"', text_blob)
            if jd_match:
                raw_html = bytes(jd_match.group(1), "utf-8").decode("unicode_escape", errors="ignore")
                return BeautifulSoup(raw_html, "html.parser").get_text(separator=" ", strip=True)
        except Exception:
            pass
        return ""

    def search_jobs(self, criteria: Dict[str, Any], limit: int = 15) -> List[JobPosting]:
        search_params = criteria.get("search_parameters", {})
        titles = search_params.get("job_titles", ["Python Developer", "Software Engineer"])
        target_locs = [l.lower() for l in search_params.get("locations", [])]
        exp_range = search_params.get("experience_range_years", {})
        min_exp = int(exp_range.get("min", 0))
        max_exp = int(exp_range.get("max", 1))

        found_jobs: List[JobPosting] = []
        seen_ids: Set[str] = set()

        # Deduplicate search queries to avoid redundant API calls
        queries: List[str] = []
        for t in titles[:8]:
            if t not in queries:
                queries.append(t)

        for query in queries:
            if len(found_jobs) >= limit:
                break

            params = {
                "minexp": min_exp,
                "maxexp": max_exp,
                "query": query,
                "page": 0,
                "posting": 0,
                "industry": "",
                "size": min(25, max(10, limit)),
            }
            try:
                resp = requests.get(
                    f"{self.API_URL}?{urllib.parse.urlencode(params)}",
                    headers=self.HEADERS,
                    timeout=12,
                )
                if resp.status_code != 200:
                    continue
                items = resp.json().get("data") or []
            except Exception as e:
                console.print(f"[yellow]Hirist API notice for '{query}': {e}[/yellow]")
                continue

            for item in items:
                if len(found_jobs) >= limit:
                    break

                raw_id = item.get("id")
                if not raw_id:
                    continue
                job_id = f"hr_{raw_id}"
                if job_id in seen_ids or self.db.job_exists(job_id):
                    continue

                item_min_exp = int(item.get("min") or 0)
                if item_min_exp > max_exp:
                    continue

                loc_names = [
                    (loc.get("name") or "").strip()
                    for loc in (item.get("locations") or item.get("location") or [])
                    if isinstance(loc, dict) and loc.get("name")
                ]
                is_wfh = bool(item.get("workFromHome"))
                loc_str = ", ".join(loc_names) if loc_names else ("Remote" if is_wfh else "India")
                if is_wfh and "remote" not in loc_str.lower():
                    loc_str = f"{loc_str} (Remote)"

                if target_locs and not is_wfh:
                    loc_lower = loc_str.lower()
                    loc_matched = (
                        "remote" in loc_lower
                        or "multiple" in loc_lower
                        or any(tl in loc_lower or ("bangalore" in tl and "bengaluru" in loc_lower) or ("bengaluru" in tl and "bangalore" in loc_lower) for tl in target_locs)
                    )
                    if not loc_matched:
                        continue

                seen_ids.add(job_id)
                title_text = (item.get("title") or item.get("jobdesignation") or "Software Engineer").strip()
                company = (
                    (item.get("companyData") or {}).get("companyName")
                    or item.get("creatorDomainName")
                    or "Confidential"
                ).strip()
                job_url = item.get("jobDetailUrl") or f"https://www.hirist.tech/j/{raw_id}"

                tags = [t.get("name", "") for t in (item.get("tags") or []) if isinstance(t, dict) and t.get("name")]
                jd_text = self._fetch_job_description(job_url)
                sal_summary = ""
                if not item.get("hideSal") and (item.get("maxSal") or 0) > 0:
                    min_sal = item.get("minSal") or 0
                    max_sal = item.get("maxSal") or 0
                    unit = "LPA" if max_sal < 1000 else "INR"
                    sal_summary = f" Salary: {min_sal}-{max_sal} {unit}."
                exp_summary = f"Experience: {item_min_exp}-{item.get('max', max_exp)} yrs.{sal_summary} Skills: {', '.join(tags)}."
                full_desc = f"{exp_summary} {jd_text}".strip()
                emails = self.email_extractor.extract_emails(full_desc)

                found_jobs.append(
                    JobPosting(
                        id=job_id,
                        platform="hirist",
                        title=title_text,
                        company=company,
                        location=loc_str,
                        url=job_url,
                        description=full_desc,
                        easy_apply=not bool(item.get("applyUrl")),
                        recruiter_emails=emails,
                    )
                )

        return found_jobs

    def apply_job(self, job: JobPosting, user_profile: Dict[str, Any]) -> bool:
        console.print(f"[bold cyan]Navigating live Hirist job page:[/bold cyan] {job.title} at {job.company}")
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
                page.goto(job.url, wait_until="domcontentloaded", timeout=25000)
                page.wait_for_timeout(2500)

                page_text = (page.inner_text("body") or "").lower()
                if "already applied" in page_text or "applied on" in page_text:
                    self.db.record_application(
                        ApplicationRecord(
                            job_id=job.id,
                            platform="hirist",
                            company=job.company,
                            role_title=job.title,
                            job_url=job.url,
                            status=ApplicationStatus.APPLIED_EASY,
                            notes="Already applied on Hirist",
                        )
                    )
                    context.close()
                    return True

                apply_btn = page.query_selector(
                    "button:has-text('Apply'), a:has-text('Apply Now'), button:has-text('Quick Apply')"
                )
                if apply_btn and apply_btn.is_visible():
                    apply_btn.click()
                    page.wait_for_timeout(2500)
                    post_text = (page.inner_text("body") or "").lower()
                    if any(k in post_text for k in ["applied successfully", "application submitted", "already applied"]):
                        self.db.record_application(
                            ApplicationRecord(
                                job_id=job.id,
                                platform="hirist",
                                company=job.company,
                                role_title=job.title,
                                job_url=job.url,
                                status=ApplicationStatus.APPLIED_EASY,
                                notes="Applied via Hirist",
                            )
                        )
                        context.close()
                        return True

                self.db.record_application(
                    ApplicationRecord(
                        job_id=job.id,
                        platform="hirist",
                        company=job.company,
                        role_title=job.title,
                        job_url=job.url,
                        status=ApplicationStatus.REQUIRES_MANUAL,
                        notes="Hirist login or external/custom application needed — queued in dashboard",
                    )
                )
                context.close()
                return True
        except Exception as e:
            console.print(f"[yellow]Error during Hirist apply for {job.company}: {e}[/yellow]")
            return False
