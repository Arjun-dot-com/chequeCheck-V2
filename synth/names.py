"""Fictional banks, branches and Indian personal names for synthetic cheques.

All bank names are invented. IFSC bank prefixes start with 'X' so they cannot
collide with a real RBI-assigned bank code (none of which begin with X).
"""

from __future__ import annotations

import re

import numpy as np
from pydantic import BaseModel

IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")


class FictionalBank(BaseModel):
    name: str
    ifsc_prefix: str  # 4 letters
    micr_bank_code: str  # 3 digits
    tagline: str
    logo_shape: str  # circle | diamond | square | triangle


FICTIONAL_BANKS: tuple[FictionalBank, ...] = (
    FictionalBank(name="Kaveri Lantern Bank", ifsc_prefix="XKLB", micr_bank_code="701", tagline="Banking by the river", logo_shape="circle"),
    FictionalBank(name="Deccan Kite Bank Ltd.", ifsc_prefix="XDKB", micr_bank_code="702", tagline="Rise with us", logo_shape="diamond"),
    FictionalBank(name="Nilgiri Meridian Bank", ifsc_prefix="XNMB", micr_bank_code="703", tagline="Since never", logo_shape="triangle"),
    FictionalBank(name="Ganga Lotus Co-op Bank", ifsc_prefix="XGLC", micr_bank_code="704", tagline="Your neighbourhood bank", logo_shape="circle"),
    FictionalBank(name="Thar Sunrise Bank", ifsc_prefix="XTSB", micr_bank_code="705", tagline="Bright savings", logo_shape="square"),
    FictionalBank(name="Malabar Pearl Bank", ifsc_prefix="XMPB", micr_bank_code="706", tagline="Treasure every rupee", logo_shape="circle"),
    FictionalBank(name="Aravalli Harbour Bank", ifsc_prefix="XAHB", micr_bank_code="707", tagline="Steady as stone", logo_shape="diamond"),
    FictionalBank(name="Konkan Monsoon Bank", ifsc_prefix="XKMB", micr_bank_code="708", tagline="Growth in every season", logo_shape="triangle"),
    FictionalBank(name="Coromandel Comet Bank", ifsc_prefix="XCCB", micr_bank_code="709", tagline="Fast. Fair. Fictional.", logo_shape="square"),
    FictionalBank(name="Vindhya Peacock Bank", ifsc_prefix="XVPB", micr_bank_code="710", tagline="Proudly synthetic", logo_shape="circle"),
)

# (city, state, 3-digit MICR city code)
CITIES: tuple[tuple[str, str, str], ...] = (
    ("Mumbai", "Maharashtra", "400"), ("Pune", "Maharashtra", "411"),
    ("Bengaluru", "Karnataka", "560"), ("Mysuru", "Karnataka", "570"),
    ("Chennai", "Tamil Nadu", "600"), ("Coimbatore", "Tamil Nadu", "641"),
    ("Hyderabad", "Telangana", "500"), ("Kolkata", "West Bengal", "700"),
    ("New Delhi", "Delhi", "110"), ("Jaipur", "Rajasthan", "302"),
    ("Ahmedabad", "Gujarat", "380"), ("Lucknow", "Uttar Pradesh", "226"),
    ("Kochi", "Kerala", "682"), ("Bhopal", "Madhya Pradesh", "462"),
    ("Patna", "Bihar", "800"), ("Bhubaneswar", "Odisha", "751"),
)

BRANCH_AREAS: tuple[str, ...] = (
    "MG Road", "Station Road", "Gandhi Nagar", "Civil Lines", "Market Yard",
    "Nehru Place", "Rajaji Street", "Lake View", "Temple Road", "Industrial Estate",
    "College Road", "Bus Stand Road", "Old Town", "Sector 12", "Main Bazaar",
)

FIRST_NAMES: tuple[str, ...] = (
    "Aarav", "Vivaan", "Aditya", "Vihaan", "Arjun", "Sai", "Reyansh", "Krishna", "Ishaan",
    "Rohan", "Rahul", "Amit", "Suresh", "Ramesh", "Mahesh", "Rajesh", "Vikram", "Karthik",
    "Pranav", "Nikhil", "Siddharth", "Harish", "Gopal", "Venkatesh", "Manoj", "Deepak",
    "Anil", "Sunil", "Prakash", "Mohammed", "Imran", "Farhan", "Joseph", "Thomas", "Gurpreet",
    "Harpreet", "Ananya", "Diya", "Aadhya", "Saanvi", "Priya", "Pooja", "Neha", "Kavya",
    "Lakshmi", "Meera", "Sunita", "Anjali", "Divya", "Shreya", "Fatima", "Ayesha", "Mary",
    "Sneha", "Revathi", "Bhavana", "Nandini", "Swati", "Rekha", "Geeta", "Keerthi", "Ishita",
)

LAST_NAMES: tuple[str, ...] = (
    "Sharma", "Verma", "Gupta", "Patel", "Shah", "Mehta", "Iyer", "Iyengar", "Nair", "Menon",
    "Pillai", "Reddy", "Rao", "Naidu", "Kumar", "Singh", "Chauhan", "Yadav", "Mishra", "Pandey",
    "Tiwari", "Joshi", "Kulkarni", "Deshpande", "Patil", "Jadhav", "Banerjee", "Chatterjee",
    "Mukherjee", "Das", "Bose", "Ghosh", "Sen", "Khan", "Ansari", "Qureshi", "D'Souza",
    "Fernandes", "Gill", "Sandhu", "Dhillon", "Bhat", "Hegde", "Shetty", "Kamath", "Agarwal",
    "Jain", "Saxena", "Srivastava", "Chopra", "Malhotra", "Kapoor", "Bhatt", "Trivedi",
)

PAYEE_ORGS: tuple[str, ...] = (
    "Sri Lakshmi Traders", "Gupta Medical Stores", "Om Sai Enterprises", "City Hardware Co.",
    "Green Leaf Caterers", "Annapurna Provisions", "Balaji Motors", "Shree Ganesh Textiles",
    "Royal Furniture House", "Sunrise Electricals", "New India Stationers", "Krishna Dairy Farm",
)

INITIALS = "ABCDEGHJKLMNPRSTV"


def sample_person_name(rng: np.random.Generator) -> str:
    first = FIRST_NAMES[int(rng.integers(len(FIRST_NAMES)))]
    last = LAST_NAMES[int(rng.integers(len(LAST_NAMES)))]
    r = rng.random()
    if r < 0.15:
        return f"{INITIALS[int(rng.integers(len(INITIALS)))]}. {first} {last}"
    if r < 0.25:
        return f"{first} {INITIALS[int(rng.integers(len(INITIALS)))]}. {last}"
    return f"{first} {last}"


def sample_payee(rng: np.random.Generator) -> str:
    r = rng.random()
    if r < 0.15:
        org = PAYEE_ORGS[int(rng.integers(len(PAYEE_ORGS)))]
        return ("M/s. " + org) if rng.random() < 0.3 else org
    if r < 0.22:
        return "Self"
    return sample_person_name(rng)


def make_ifsc(bank: FictionalBank, rng: np.random.Generator) -> str:
    branch = "".join(str(int(d)) for d in rng.integers(0, 10, size=6))
    ifsc = f"{bank.ifsc_prefix}0{branch}"
    assert IFSC_RE.match(ifsc), ifsc
    return ifsc


def make_account_number(rng: np.random.Generator) -> str:
    length = int(rng.choice([11, 12, 13, 14, 15, 16]))
    first = str(int(rng.integers(1, 10)))
    return first + "".join(str(int(d)) for d in rng.integers(0, 10, size=length - 1))
