import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, field_validator, model_validator

from app.agents.job_analysis import DEFAULT_WEIGHTS

JobSource = Literal["remotive", "arbeitnow", "adzuna", "jsearch", "mnc", "company"]
_COMPANY_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .&'_:-]{1,59}$")


class JobIn(BaseModel):
    """A job the user adds manually (pasted from a posting)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    company: str = Field(min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    remote: bool = False
    job_type: str | None = Field(default=None, max_length=40)
    url: HttpUrl | None = None
    salary_text: str | None = Field(default=None, max_length=100)
    description: str = Field(min_length=20, max_length=30000)


class DiscoverIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=2, max_length=100)
    location: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=15, ge=1, le=30)
    sources: list[JobSource] = Field(default_factory=lambda: ["remotive", "arbeitnow"], min_length=1, max_length=6)
    companies: list[str] = Field(default_factory=list, max_length=15)
    page: int = Field(default=1, ge=1, le=10)

    @field_validator("sources")
    @classmethod
    def _no_duplicate_sources(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))

    @field_validator("companies")
    @classmethod
    def _clean_companies(cls, value: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(name.strip() for name in value if name.strip()))
        for name in cleaned:
            if not _COMPANY_NAME.match(name):
                raise ValueError("Company names can use letters, numbers, spaces and . & ' _ - only (2 to 60 characters)")
        return cleaned

    @model_validator(mode="after")
    def _company_source_needs_names(self):
        if "company" in self.sources and not self.companies:
            raise ValueError("Add at least one company name to search company career pages")
        return self


class MatchWeightsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skills: float = Field(default=DEFAULT_WEIGHTS["skills"], ge=0, le=100)
    role: float = Field(default=DEFAULT_WEIGHTS["role"], ge=0, le=100)
    experience: float = Field(default=DEFAULT_WEIGHTS["experience"], ge=0, le=100)
    responsibilities: float = Field(default=DEFAULT_WEIGHTS["responsibilities"], ge=0, le=100)
    education: float = Field(default=DEFAULT_WEIGHTS["education"], ge=0, le=100)
    location: float = Field(default=DEFAULT_WEIGHTS["location"], ge=0, le=100)
    preferences: float = Field(default=DEFAULT_WEIGHTS["preferences"], ge=0, le=100)

    @model_validator(mode="after")
    def _not_all_zero(self):
        if sum(self.model_dump().values()) <= 0:
            raise ValueError("At least one weight must be greater than zero")
        return self


class ScamAssessIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=20, max_length=30000)
    title: str | None = Field(default=None, max_length=200)
    company: str | None = Field(default=None, max_length=200)
    url: HttpUrl | None = None
    contact_email: EmailStr | None = None
    save: bool = True
