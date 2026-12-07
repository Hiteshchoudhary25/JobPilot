import os
import re
import warnings
from typing import Dict, Any, Tuple, Optional, List

warnings.filterwarnings("ignore", category=FutureWarning)

try:
    import google.generativeai as genai
    HAS_GENAI = True
except ImportError:
    HAS_GENAI = False

class LLMAssistant:
    def __init__(self, provider: str = "gemini", model: str = "gemini-1.5-flash"):
        self.provider = provider
        self.model_name = model
        self.api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or os.environ.get("OPENAI_API_KEY")
        self.genai_model = None
        self._init_genai()

    def _init_genai(self):
        """Initialize Google Generative AI if key is present and package is installed."""
        if HAS_GENAI and self.api_key:
            try:
                genai.configure(api_key=self.api_key)
                # Try requested model with fallback
                self.genai_model = genai.GenerativeModel(self.model_name)
            except Exception:
                try:
                    self.genai_model = genai.GenerativeModel("gemini-1.5-flash")
                except Exception:
                    self.genai_model = None

    def evaluate_fit(self, job_title: str, job_description: str, profile: Dict[str, Any]) -> Tuple[int, str]:
        """Calculates a match percentage score (0-100) and rationale from the candidate profile."""
        user_skills = [s.lower() for s in profile.get("skills", {}).get("primary", [])]
        user_skills += [s.lower() for s in profile.get("skills", {}).get("secondary", [])]
        preferred_roles = [r.lower() for r in profile.get("job_preferences", {}).get("preferred_roles", [])]
        years_exp = profile.get("answers_to_common_questions", {}).get("years_of_experience", 0)

        text_to_check = f"{job_title} {job_description}".lower()
        title_lower = job_title.lower()
        matched_skills = [skill for skill in user_skills if skill in text_to_check]

        # Reject senior/leadership titles immediately for fresher profile
        if years_exp == 0 and re.search(
            r"\b(senior|sr\.?|lead|principal|staff|architect|manager|director|head|vp|chief|sme|sde[\s-]*(?:2|3|ii|iii)|level[\s-]*[2345]|l[456])\b",
            title_lower,
        ):
            return 25, f"Senior role ineligible for fresher profile: {job_title}"

        # Penalize stacks clearly unrelated to the candidate's primary Python/Backend/AI stack
        irrelevant_tech = [
            "wordpress", "shopify", "magento", "drupal", "php", "laravel",
            "graphic design", "game developer", "blockchain", "solidity",
            "salesforce", "vlocity", "apex", "lwc", "sap", "servicenow",
            "ruby", "rails", ".net", "c#", "golang", "ios", "android", "flutter",
            "java developer", "spring boot",
        ]
        if any(tech in title_lower and tech not in user_skills for tech in irrelevant_tech) and "python" not in title_lower:
            return 30, f"Non-Python / unrelated stack for candidate profile: {job_title}"

        role_match = any(
            role in title_lower or any(tok in title_lower for tok in role.split() if len(tok) > 2)
            for role in preferred_roles
        )
        core_title_keywords = [
            "python", "software", "sde", "backend", "ai", "ml", "machine learning",
            "llm", "full stack", "fullstack", "fastapi", "developer", "engineer", "intern",
        ]
        has_core_signal = role_match or any(w in title_lower for w in core_title_keywords)
        has_python_signal = any(k in text_to_check for k in ["python", "fastapi", "django", "flask", "langchain", "llm"])

        base_score = 50
        if user_skills:
            match_ratio = len(matched_skills) / max(4, len(user_skills[:8]))
            score = int(base_score + min(40, match_ratio * 46))
        else:
            score = 65

        if has_core_signal:
            score = min(98, score + 8)
        else:
            score = min(score, 60)

        if has_python_signal:
            score = min(99, score + 8)

        matched_str = ", ".join(matched_skills[:5]) if matched_skills else "General engineering alignment"
        reason = f"Matched skills: {matched_str}. Profile aligned."
        return max(30, min(99, score)), reason

    def generate_cold_email(self, job_title: str, company: str, job_description: str, profile: Dict[str, Any]) -> Dict[str, str]:
        """Generates a concise 3-bullet recruiter cold email pitch."""
        personal = profile.get("personal_info", {})
        candidate_name = personal.get("full_name", "Candidate")
        phone = personal.get("phone", "")
        linkedin = personal.get("linkedin_url", "")
        portfolio = personal.get("portfolio_url", "")
        github = personal.get("github_url", "")
        primary_lang = profile.get("answers_to_common_questions", {}).get("primary_programming_language", "Python")
        skills_list = profile.get("skills", {}).get("primary", [primary_lang, "FastAPI", "REST APIs", "SQL"])
        skills_summary = ", ".join(skills_list[:4])
        years_exp = profile.get("answers_to_common_questions", {}).get("years_of_experience", 0)
        exp_label = "Fresher" if years_exp == 0 else f"{years_exp}+ Yrs Exp"

        subject = f"Application: {job_title} - {candidate_name} ({exp_label} | {skills_summary})"

        links = [url for url in (linkedin, github, portfolio) if url]
        links_suffix = f" ({' | '.join(links)})" if links else ""
        contact_parts = [p for p in (candidate_name, personal.get("email", ""), phone) if p]
        contact_line = " | ".join(contact_parts)

        body = (
            f"Hi {company} Team — {job_title}:\n"
            f"- {exp_label} {primary_lang} Engineer ({skills_summary}) with backend & AI internship experience.\n"
            f"- Built FastAPI, REST API & LLM projects; resume attached{links_suffix}.\n"
            f"- Available immediately | {contact_line}"
        )
        return {"subject": subject, "body": body}

    def _build_candidate_summary(self, profile: Dict[str, Any]) -> str:
        """Builds a concise candidate summary from the loaded user profile."""
        personal = profile.get("personal_info", {})
        comp = profile.get("compensation_and_notice", {})
        edu = (profile.get("education") or [{}])[0]
        answers = profile.get("answers_to_common_questions", {})
        skills = ", ".join((profile.get("skills", {}).get("primary") or [])[:6])
        primary_lang = answers.get("primary_programming_language", "Python")
        return (
            f"Name: {personal.get('full_name', 'Candidate')}\n"
            f"Experience Level: {answers.get('experience_level', 'Fresher')} "
            f"({answers.get('years_of_experience', 0)} yrs full-time, {answers.get('total_internships', 1)} internship)\n"
            f"Primary Programming Language: {primary_lang}\n"
            f"Skills: {skills}\n"
            f"Summary: {profile.get('professional_summary', '').strip()}\n"
            f"Education: {edu.get('degree', '')} from {edu.get('institution', '')} ({edu.get('graduation_year', '')}).\n"
            f"Notice Period: {comp.get('notice_period_days', 0)} days. "
            f"Current CTC: {comp.get('current_ctc_lpa', 0)} LPA. "
            f"Expected CTC: {comp.get('expected_ctc_lpa', 9)} LPA. "
            f"Expected Internship Stipend: {comp.get('expected_internship_stipend_inr', 35000)} INR/month.\n"
            f"Location: {personal.get('location', 'India')}. "
            f"Willing to relocate: {answers.get('willing_to_relocate', True)}. Sponsorship needed: No."
        )

    def answer_form_question(self, question: str, profile: Dict[str, Any], input_type: str = "text", max_length: Optional[int] = None) -> str:
        """Generates intelligent, highly accurate answers to custom application screening questions."""
        # 1. Try AI generation via Gemini if available
        if self.genai_model:
            try:
                candidate_summary = self._build_candidate_summary(profile)
                type_constraint = "Respond with ONLY an integer or decimal number, no letters or units." if input_type == "number" else "Respond concisely and professionally."
                length_constraint = f"Maximum length {max_length} characters." if max_length else "Under 150 characters."

                prompt = (
                    f"You are autofilling a job application form question for this candidate:\n{candidate_summary}\n\n"
                    f"Question: \"{question}\"\n"
                    f"Instructions: {type_constraint} {length_constraint} Do not add fluff, markdown, or commentary. Output the direct answer only."
                )
                resp = self.genai_model.generate_content(prompt)
                if resp and resp.text:
                    cleaned = resp.text.strip().replace('"', '').replace("'", "")
                    if input_type == "number":
                        # Extract digits/decimal
                        num_match = re.search(r"[-+]?(?:\d*\.\d+|\d+)", cleaned)
                        if num_match:
                            return num_match.group(0)
                    elif cleaned:
                        return cleaned[:max_length] if max_length else cleaned
            except Exception:
                pass

        # 2. Comprehensive semantic inference engine (offline fallback)
        return self._semantic_fallback_answer(question, profile, input_type=input_type, max_length=max_length)

    def choose_best_option(self, question: str, options: List[str], profile: Dict[str, Any]) -> str:
        """Selects the best matching option from a dropdown or radio list based on the candidate's profile."""
        if not options:
            return ""

        # Filter out empty or placeholder options
        valid_opts = [
            opt for opt in options 
            if opt and opt.strip().lower() not in ["", "select", "select an option", "choose", "please select", "--", "none", "select..."]
        ]
        if not valid_opts:
            return options[0]

        # 1. Try Gemini option selection if available
        if self.genai_model:
            try:
                candidate_summary = self._build_candidate_summary(profile)
                prompt = (
                    f"Candidate Profile:\n{candidate_summary}\n\n"
                    f"Form Question: \"{question}\"\n"
                    f"Available Options: {valid_opts}\n\n"
                    f"Which ONE exact option from the list should the candidate select? Return ONLY the exact text of that option."
                )
                resp = self.genai_model.generate_content(prompt)
                if resp and resp.text:
                    cleaned = resp.text.strip().replace('"', '').replace("'", "")
                    for opt in valid_opts:
                        if opt.lower() == cleaned.lower() or opt.lower() in cleaned.lower():
                            return opt
            except Exception:
                pass

        # 2. Semantic option matcher
        return self._semantic_fallback_choose(question, valid_opts, profile)

    def _semantic_fallback_answer(self, question: str, profile: Dict[str, Any], input_type: str = "text", max_length: Optional[int] = None) -> str:
        q_lower = question.lower()
        answers = profile.get("answers_to_common_questions", {})
        comp = profile.get("compensation_and_notice", {})
        personal = profile.get("personal_info", {})
        education = profile.get("education", [{}])[0]
        work_auth = profile.get("work_authorization", {})

        # 1. Numeric inputs
        if input_type == "number":
            # Notice period in days
            if any(w in q_lower for w in ["notice", "serving"]):
                return str(comp.get("notice_period_days", 30))
            # Internship stipend
            if "stipend" in q_lower:
                return str(comp.get("expected_internship_stipend_inr", 35000))
            # CTC in hundreds
            if any(w in q_lower for w in ["100", "hundred", "/ 100", "/100"]):
                return str(comp.get("expected_ctc_hundreds", 6000) if any(w in q_lower for w in ["expected", "desired"]) else comp.get("current_ctc_hundreds", 4250))
            # CTC in LPA
            if any(w in q_lower for w in ["lpa", "lakh"]):
                return str(comp.get("expected_ctc_lpa", 6.0) if any(w in q_lower for w in ["expected", "desired"]) else comp.get("current_ctc_lpa", 4.25))
            # Full INR CTC
            if any(w in q_lower for w in ["ctc", "salary", "inr", "rupee"]):
                return str(comp.get("expected_ctc_inr", 600000) if any(w in q_lower for w in ["expected", "desired"]) else comp.get("current_ctc_inr", 425000))
            # Ratings on scale
            if any(w in q_lower for w in ["scale of 1-5", "1 to 5", "out of 5", "rating 1-5"]):
                return "4"
            if any(w in q_lower for w in ["scale of 1-10", "1 to 10", "out of 10", "rating 1-10"]):
                return "8"
            # Percentage / CGPA
            if any(w in q_lower for w in ["cgpa", "gpa", "percentage", "marks"]):
                return "8.4" if "gpa" in q_lower or "cgpa" in q_lower else "84"
            # Graduation year
            if any(w in q_lower for w in ["graduation year", "passing year", "year of completion"]):
                return str(education.get("graduation_year", 2026))
            # Skill years:
            default_yrs = str(answers.get("years_of_experience", 0))
            if any(w in q_lower for w in ["python", "fastapi", "rest", "api", "sql"]):
                return "1" if int(answers.get("years_of_experience", 0)) == 0 else default_yrs
            return default_yrs

        # 2. Text / Textarea inputs
        if any(w in q_lower for w in ["primary programming language", "main programming language", "preferred programming language", "primary language"]):
            return answers.get("primary_programming_language", "Python")
        # Education details
        if any(w in q_lower for w in ["highest qualification", "highest degree", "highest level of education", "degree"]):
            return education.get("degree", "Bachelor of Engineering in Computer Science")
        if any(w in q_lower for w in ["university", "college", "institution", "school"]):
            return education.get("institution", "R.N. Shetty Institute of Technology")
        if any(w in q_lower for w in ["major", "specialization", "branch", "field of study"]):
            return education.get("specialization", "Artificial Intelligence and Data Science")
        if any(w in q_lower for w in ["graduation year", "year of pass", "year of graduation"]):
            return str(education.get("graduation_year", 2027))

        # Notice Period
        if any(w in q_lower for w in ["notice period", "notice days", "how soon can you join", "joining time"]):
            days = comp.get("notice_period_days", 0)
            return "Immediate" if days == 0 else f"{days} days (negotiable)"

        # Stipend & CTC
        if "stipend" in q_lower:
            return f"{comp.get('expected_internship_stipend_inr', 35000)} INR/month"
        if any(w in q_lower for w in ["current ctc", "current salary", "present ctc"]):
            return f"{comp.get('current_ctc_lpa', 0)} LPA"
        if any(w in q_lower for w in ["expected ctc", "expected salary"]):
            return f"{comp.get('expected_ctc_lpa', 9)} LPA"

        # Work authorization / Sponsorship
        if any(w in q_lower for w in ["sponsorship", "visa", "require sponsorship"]):
            return "No"
        if any(w in q_lower for w in ["authorized", "legally authorized", "work permit", "eligible to work in india"]):
            return "Yes"

        # Relocation / Shifts / Commute / Travel
        if any(w in q_lower for w in ["relocate", "relocation", "willing to move"]):
            return "Yes, willing to relocate"
        if any(w in q_lower for w in ["remote", "hybrid", "work from office", "wfo", "commute"]):
            return "Yes, comfortable working from office, hybrid, or remote"
        if any(w in q_lower for w in ["shift", "rotational", "night shift"]):
            return "Yes, flexible and comfortable with assigned shifts"

        # Experience & Skill checks
        if any(w in q_lower for w in ["years of experience", "how many years"]):
            return str(answers.get("years_of_experience", 0))

        # Boolean inquiry ("Do you have experience...", "Have you worked with...")
        if any(q_lower.startswith(prefix) for prefix in ["do you", "have you", "are you", "can you", "will you"]):
            # Negative triggers
            if any(w in q_lower for w in ["criminal", "felony", "misdemeanor", "non-compete", "sponsorship", "disciplinary"]):
                return "No"
            return "Yes"

        # Open-ended motivation / summary questions
        if any(w in q_lower for w in ["why should we hire", "why are you interested", "tell us about yourself", "cover letter", "summary", "briefly describe"]):
            desc = (profile.get("professional_summary") or "").strip() or (
                "Software Engineer with hands-on experience in Python, REST APIs, FastAPI, databases, and AI-powered applications."
            )
            return desc[:max_length] if max_length else desc

        # General affirmative, professional answer
        return "Yes, proficient and experienced with relevant production implementations."

    def _semantic_fallback_choose(self, question: str, options: List[str], profile: Dict[str, Any]) -> str:
        q_lower = question.lower()

        # 1. Sponsorship / Visa
        if any(w in q_lower for w in ["sponsorship", "visa", "require sponsorship"]):
            for opt in options:
                if any(w in opt.lower() for w in ["no", "not require", "neither", "don't require", "do not require"]):
                    return opt

        # 2. Work Authorization / Citizenship
        if any(w in q_lower for w in ["authorized", "citizen", "work permit", "authorization"]):
            for opt in options:
                if any(w in opt.lower() for w in ["citizen", "authorized", "yes", "permanent resident"]):
                    return opt

        # 3. Education Degree
        if any(w in q_lower for w in ["education", "degree", "qualification"]):
            for opt in options:
                if any(w in opt.lower() for w in ["bachelor", "b.tech", "undergraduate", "b.e", "graduate", "college degree"]):
                    return opt

        # 4. Notice Period
        if any(w in q_lower for w in ["notice", "joining", "how soon"]):
            notice_days = profile.get("compensation_and_notice", {}).get("notice_period_days", 0)
            if notice_days == 0:
                priority_terms = [r"\bimmediate", r"\b0\s*days?\b", r"\b15\s*days?\b", r"<\s*1\s*month", r"less than 30", r"\b1\s*month\b", r"\b30\s*days?\b"]
            elif notice_days <= 15:
                priority_terms = [r"\b15\s*days?\b", r"\bimmediate", r"\b0\s*days?\b", r"<\s*1\s*month", r"less than 30", r"\b1\s*month\b", r"\b30\s*days?\b"]
            else:
                priority_terms = [r"\b30\s*days?\b", r"\b1\s*month\b", r"\bimmediate", r"\b15\s*days?\b", r"<\s*1\s*month", r"less than 30", r"\b1 to 30\b"]
            for pattern in priority_terms:
                for opt in options:
                    if re.search(pattern, opt.lower()):
                        return opt

        # 5. Gender
        if any(w in q_lower for w in ["gender", "sex"]):
            for opt in options:
                if opt.strip().lower() == "male":
                    return opt
                if "prefer not to say" in opt.lower() or "decline" in opt.lower():
                    return opt

        # 5b. Primary programming language
        if any(w in q_lower for w in ["programming language", "primary language", "preferred language"]):
            primary_lang = profile.get("answers_to_common_questions", {}).get("primary_programming_language", "Python").lower()
            for opt in options:
                if primary_lang in opt.lower():
                    return opt

        # 6. Experience brackets
        if any(w in q_lower for w in ["experience", "years"]):
            yrs = profile.get("answers_to_common_questions", {}).get("years_of_experience", 0)
            brackets = (
                ["fresher", "0-1", "0 to 1", "less than 1", "0 year", "entry", "intern", "0-2"]
                if yrs == 0
                else ["0-1", "1-2", "1 to 2", "0-2", "1 year"]
            )
            for b in brackets:
                for opt in options:
                    if b in opt.lower():
                        return opt

        # 7. English / Communication Proficiency
        if any(w in q_lower for w in ["english", "communication", "language"]):
            for opt in options:
                if any(w in opt.lower() for w in ["fluent", "professional", "advanced", "native"]):
                    return opt

        # 8. Proficiency levels in tech
        if any(w in q_lower for w in ["proficiency", "level", "skill"]):
            for opt in options:
                if any(w in opt.lower() for w in ["intermediate", "advanced", "proficient", "expert"]):
                    return opt

        # 9. Shifts / Relocation / Remote
        if any(w in q_lower for w in ["relocate", "relocation", "shift", "remote", "hybrid"]):
            for opt in options:
                if any(w in opt.lower() for w in ["yes", "flexible", "hybrid", "willing", "open"]):
                    return opt

        # 10. General affirmative choice
        for opt in options:
            if opt.strip().lower() in ["yes", "true", "i agree", "agree", "acknowledged"]:
                return opt

        # Default: first non-empty option
        return options[0]