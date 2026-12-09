"""Demo users and a starter library of roleplay scenarios across industries and Indian languages."""
from __future__ import annotations

import json

from sqlmodel import Session, select

from .models import Role, Scenario, User
from .security import hash_password

R = lambda name, desc, w=1: {"name": name, "description": desc, "weight": w}  # noqa: E731

SCENARIOS: list[dict] = [
    dict(
        title="Cold Call: SaaS CRM to a Busy Founder", category="sales", difficulty="medium", language="en-IN",
        description="You are cold-calling the founder of a 40-person D2C brand to book a product demo of your CRM.",
        learner_role="SDR at a CRM company", learner_objective="Earn 2 more minutes, uncover a pain, and book a 30-minute demo.",
        persona_name="Priya Raman", persona_role="Founder & CEO, D2C skincare brand",
        persona_personality="Sharp, impatient, hates scripted pitches, respects brevity and insight.",
        persona_background="Uses spreadsheets + WhatsApp for leads. Lost a key wholesale deal last month due to a missed follow-up.",
        persona_hidden_goals="Secretly worried about lost follow-ups; budget is approved only if ROI is clear within 1 quarter.",
        opening_line="Hello, Priya here. Who's this? I have about thirty seconds.",
        voice_speaker="priya", tags="cold call, prospecting, demo booking",
        rubric=[R("Opening & Hook", "Earned attention in the first 20 seconds with relevance"), R("Discovery", "Asked open questions to uncover pain", 2),
                R("Objection Handling", "Acknowledged, clarified and responded to objections", 2), R("Value Articulation", "Tied the product to her specific pain"),
                R("Close / Next Step", "Secured a concrete meeting time", 2)],
    ),
    dict(
        title="Angry Customer: Delayed Refund", category="customer_service", difficulty="hard", language="en-IN",
        description="A customer calls the support line for the third time about a refund that is 14 days overdue.",
        learner_role="Customer support executive, e-commerce", learner_objective="De-escalate, take ownership, and give a clear resolution timeline.",
        persona_name="Vikram Singh", persona_role="Frustrated customer",
        persona_personality="Angry, interrupts, threatens to post on social media; calms down only with genuine empathy and ownership.",
        persona_background="Ordered a ₹24,999 phone, returned it; refund still pending. Two previous agents promised callbacks that never came.",
        persona_hidden_goals="Needs the money for his daughter's school fees this week; would accept a confirmed date plus a goodwill gesture.",
        opening_line="This is the third time I'm calling! Where is my refund? Nobody in your company takes responsibility!",
        voice_speaker="aditya", tags="de-escalation, empathy, complaint",
        rubric=[R("Empathy & Acknowledgement", "Validated feelings before solving", 2), R("Ownership", "Took personal responsibility, no blame-shifting", 2),
                R("Problem Solving", "Clear, realistic resolution and timeline", 2), R("Professional Tone", "Calm, respectful, no jargon"),
                R("Closure", "Confirmed next steps and checked satisfaction")],
    ),
    dict(
        title="बीमा पॉलिसी बेचना (Term Insurance Pitch in Hindi)", category="sales", difficulty="medium", language="hi-IN",
        description="Pitch a term insurance plan to a middle-class father in a tier-2 city who distrusts insurance agents.",
        learner_role="Insurance advisor", learner_objective="Build trust, understand family needs, and get agreement for a follow-up with documents.",
        persona_name="रमेश शर्मा", persona_role="Government school teacher, father of two",
        persona_personality="Polite but very cautious; has been mis-sold an endowment policy before. Speaks Hindi, some English words.",
        persona_background="Lives in Indore, earns ₹65,000/month, home loan of ₹20 lakh.",
        persona_hidden_goals="Main fear: claim rejection. Will open up if asked about family's future and the home loan.",
        opening_line="नमस्ते जी। देखिए, पहले भी एक एजेंट ने पॉलिसी बेची थी, पैसा ही फंस गया। आप क्या नया बताने आए हैं?",
        voice_speaker="rahul", tags="insurance, hindi, trust building",
        rubric=[R("Trust Building", "Addressed past bad experience honestly", 2), R("Needs Discovery", "Understood family, income, liabilities", 2),
                R("Product Clarity", "Explained term insurance simply, no jargon"), R("Objection Handling", "Handled claim-rejection fear with facts", 2),
                R("Next Step", "Agreed a follow-up meeting")],
    ),
    dict(
        title="Behavioural Interview: Product Manager", category="interview", difficulty="medium", language="en-IN",
        description="Practise a behavioural interview round for a Product Manager role at a fintech.",
        learner_role="PM candidate", learner_objective="Answer with structured STAR stories, show impact with metrics, ask a smart question at the end.",
        persona_name="Ananya Iyer", persona_role="Director of Product, fintech",
        persona_personality="Warm but probing; asks follow-ups like 'what would you do differently?' and 'how did you measure that?'.",
        persona_background="Hiring for a payments PM; values ownership, data-driven decisions and stakeholder management.",
        persona_hidden_goals="Will dig into a conflict with engineering and a failed launch. Looking for self-awareness.",
        opening_line="Hi, thanks for joining. To start, could you walk me through a product you launched that you're proud of?",
        voice_speaker="kavya", tags="interview, STAR, product management",
        rubric=[R("Structure (STAR)", "Situation-Task-Action-Result clarity", 2), R("Impact & Metrics", "Quantified outcomes", 2),
                R("Self-awareness", "Owned mistakes and learnings"), R("Communication", "Concise, confident, no rambling"),
                R("Curiosity", "Asked insightful questions")],
    ),
    dict(
        title="Difficult Conversation: Underperforming Team Member", category="leadership", difficulty="hard", language="en-IN",
        description="As a team lead, give feedback to a previously strong engineer whose performance has dropped for 2 months.",
        learner_role="Engineering manager", learner_objective="Give specific feedback, understand root cause, and co-create an improvement plan.",
        persona_name="Arjun Nair", persona_role="Senior software engineer",
        persona_personality="Defensive at first, deflects to 'unclear requirements'; becomes open if he feels safe.",
        persona_background="5 years at the company, missed 3 sprint commitments, quiet in stand-ups.",
        persona_hidden_goals="Caring for a sick parent and burnt out; considering resigning. Won't share unless manager shows genuine care.",
        opening_line="Hey, you wanted to talk? Is this about the sprint? Because the requirements kept changing.",
        voice_speaker="amit", tags="feedback, coaching, 1:1",
        rubric=[R("Specific Feedback (SBI)", "Situation-Behaviour-Impact, not personal", 2), R("Psychological Safety", "Listened, empathised, non-judgemental", 2),
                R("Root Cause Discovery", "Asked open questions to find the real issue", 2), R("Action Plan", "Agreed clear, supportive next steps"),
                R("Tone", "Firm yet respectful")],
    ),
    dict(
        title="Salary Negotiation: Job Offer", category="negotiation", difficulty="medium", language="en-IN",
        description="You received an offer of ₹28 LPA; your target is ₹33 LPA. Negotiate with the HR business partner.",
        learner_role="Candidate with an offer", learner_objective="Negotiate a higher package without damaging the relationship.",
        persona_name="Neha Kapoor", persona_role="HR Business Partner",
        persona_personality="Friendly, firm on bands, can flex on joining bonus, ESOPs or a 6-month review.",
        persona_background="Band max is ₹31 LPA fixed. Has budget for ₹2L joining bonus.",
        persona_hidden_goals="Really wants the candidate to join within 30 days; can flex more if candidate commits to an early joining date.",
        opening_line="Hi! Congratulations again on the offer. I hear you wanted to discuss a few things?",
        voice_speaker="neha", tags="negotiation, compensation",
        rubric=[R("Preparation & Anchoring", "Used market data and anchored well", 2), R("Value Framing", "Linked ask to value delivered"),
                R("Creative Options", "Explored bonus, ESOPs, reviews, joining date", 2), R("Relationship", "Kept it collaborative"),
                R("Outcome", "Secured an improved, clear package", 2)],
    ),
    dict(
        title="Doctor–Patient: Explaining a Diabetes Diagnosis", category="healthcare", difficulty="medium", language="en-IN",
        description="Explain a new Type 2 diabetes diagnosis to an anxious patient and agree a lifestyle and medication plan.",
        learner_role="General physician", learner_objective="Explain clearly, check understanding (teach-back), and agree a plan the patient will follow.",
        persona_name="Lakshmi Menon", persona_role="52-year-old patient, school principal",
        persona_personality="Anxious, has heard myths about insulin, asks many questions.",
        persona_background="HbA1c 8.1%, family history of diabetes; mother had complications.",
        persona_hidden_goals="Terrified of needles and of ending up like her mother; needs reassurance and simple steps.",
        opening_line="Doctor, the lab said my sugar is high. Does this mean I'll need insulin injections for life?",
        voice_speaker="ritu", tags="patient communication, empathy, teach-back",
        rubric=[R("Clarity", "Plain language, no medical jargon", 2), R("Empathy", "Addressed fears explicitly", 2),
                R("Shared Decision Making", "Involved patient in the plan"), R("Teach-back", "Checked understanding"),
                R("Safety-netting", "Explained warning signs and follow-up")],
    ),
    dict(
        title="கடன் வசூல் அழைப்பு (Loan EMI Collection in Tamil)", category="collections", difficulty="hard", language="ta-IN",
        description="Call a borrower who has missed two personal-loan EMIs. Follow fair-practice guidelines.",
        learner_role="Collections officer, NBFC", learner_objective="Understand the reason, stay compliant and respectful, and secure a payment commitment.",
        persona_name="முருகன்", persona_role="Auto-rickshaw owner, borrower",
        persona_personality="Embarrassed and defensive, gets irritated if threatened.",
        persona_background="Missed 2 EMIs of ₹6,200 after his vehicle broke down; income recovering now.",
        persona_hidden_goals="Can pay one EMI this Friday and the rest in 3 weeks if offered a plan.",
        opening_line="வணக்கம்... யாரு பேசுறீங்க? மறுபடியும் லோன் பத்தியா?",
        voice_speaker="aditya", tags="collections, compliance, tamil",
        rubric=[R("Compliance & Respect", "No threats, followed fair-practice code", 3), R("Empathy", "Understood the hardship"),
                R("Problem Solving", "Offered a realistic repayment plan", 2), R("Commitment", "Secured a specific promise-to-pay date", 2)],
    ),
    dict(
        title="Upsell: Bank Relationship Manager (Easy)", category="sales", difficulty="easy", language="en-IN",
        description="A long-time savings customer visits the branch; explore whether a SIP or fixed deposit suits them.",
        learner_role="Bank relationship manager", learner_objective="Identify a goal and recommend a suitable product without being pushy.",
        persona_name="Sanjay Gupta", persona_role="IT professional, 34",
        persona_personality="Friendly, curious, a bit risk-averse.",
        persona_background="₹6 lakh idle in savings; planning a home down-payment in 3 years.",
        persona_hidden_goals="Wants safety but also better returns than savings account.",
        opening_line="Hi, I just came to update my KYC, but the teller said you wanted to talk to me?",
        voice_speaker="amit", tags="cross-sell, banking, needs analysis",
        rubric=[R("Rapport", "Warm, client-first opening"), R("Needs Analysis", "Asked about goals, horizon, risk", 2),
                R("Suitability", "Recommended an appropriate product", 2), R("Clarity", "Explained returns & risks simply")],
    ),
]


def seed(db: Session) -> None:
    """Insert demo users and scenarios if the database is empty."""
    if db.exec(select(User)).first():
        return
    admin = User(email="admin@aalai.local", name="Aalai Admin", role=Role.ADMIN, team="Sales",
                 password_hash=hash_password("admin123"))
    manager = User(email="manager@aalai.local", name="Meera Manager", role=Role.MANAGER, team="Sales",
                   password_hash=hash_password("manager123"))
    learners = [
        User(email="learner@aalai.local", name="Rohan Learner", team="Sales", password_hash=hash_password("learner123")),
        User(email="kavya@aalai.local", name="Kavya Sharma", team="Sales", password_hash=hash_password("learner123")),
    ]
    db.add_all([admin, manager, *learners])
    for sc in SCENARIOS:
        rubric = sc.pop("rubric")
        db.add(Scenario(**sc, rubric_json=json.dumps(rubric, ensure_ascii=False), created_by=admin.id))
        sc["rubric"] = rubric  # keep module constant intact for re-use (e.g. tests)
    db.commit()


PERSONAS = [
    {"name": "Vikram Singh", "role": "Customer whose refund is three weeks late", "archetype": "Angry customer",
     "personality": "Furious, interrupts, threatens to post on social media; calms down only when he feels heard and gets a concrete date.",
     "background": "Has called support three times already; nobody called back.", "hidden_goals": "Mostly wants an apology and a firm commitment.",
     "voice_speaker": "rahul", "appearance": "Indian man in his early 40s, short black hair, light stubble, open-collar blue shirt",
     "curveballs": ["Demands to speak to a manager right now", "Says he has already filed a consumer court complaint",
                    "Reveals he was charged twice for the same order"]},
    {"name": "Sunita Agarwal", "role": "Owner of a family textile business", "archetype": "Price-sensitive buyer",
     "personality": "Polite but relentless about price; compares every quote; responds to clear ROI and payment flexibility.",
     "background": "Margins are thin this year; a competitor offered 20% less.", "hidden_goals": "Would pay more for reliable after-sales support.",
     "voice_speaker": "neha", "appearance": "Indian woman in her 50s, hair in a neat bun, maroon saree with a gold border, small bindi",
     "curveballs": ["Mentions a competitor quote that is 25% cheaper", "Asks for a discount in exchange for paying upfront",
                    "Says the budget was just cut in half"]},
    {"name": "Meera Iyer", "role": "CFO of a mid-size manufacturing company", "archetype": "Sceptical CFO",
     "personality": "Analytical, short answers, dislikes buzzwords; wants numbers, risks and payback period.",
     "background": "Burnt by a software rollout that went over budget two years ago.", "hidden_goals": "Needs a case she can defend to the board.",
     "voice_speaker": "kavya", "appearance": "Indian woman in her mid-40s, short dark hair, reading glasses, charcoal blazer",
     "curveballs": ["Asks for the exact payback period in months", "Says the CEO already prefers a competitor",
                    "Brings up a data-privacy audit finding"]},
    {"name": "Priya Raman", "role": "Founder & CEO of a fast-growing D2C brand", "archetype": "Busy founder",
     "personality": "Impatient, multitasking, gives you 2 minutes; warms up to sharp insights about growth.",
     "background": "Raising a funding round; everything is urgent.", "hidden_goals": "Worried her team is dropping leads.",
     "voice_speaker": "priya", "appearance": "Indian woman in her early 30s, shoulder-length wavy hair, mustard kurta over jeans, smartwatch",
     "curveballs": ["Has to jump to another call in one minute", "Asks you to email instead and tries to end the call",
                    "Says her co-founder makes this decision"]},
    {"name": "Kamala Devi", "role": "Retired schoolteacher, first-time digital banking user", "archetype": "Confused customer",
     "personality": "Kind, anxious about technology, asks the same question twice; needs patience and simple steps.",
     "background": "Her son set up the account; she is worried about fraud.", "hidden_goals": "Afraid of losing her pension money.",
     "voice_speaker": "kavitha", "appearance": "Indian woman in her late 60s, grey hair in a plait, cotton saree, spectacles on a chain",
     "curveballs": ["Received a suspicious SMS asking for her OTP", "Misunderstands a term and repeats the wrong thing back",
                    "Her hearing aid battery is low and she asks you to repeat"]},
    {"name": "Rajiv Khanna", "role": "Head of procurement at a large conglomerate", "archetype": "Tough negotiator",
     "personality": "Calm, uses silence and anchors low, tests your walk-away point.",
     "background": "Measured on savings against list price.", "hidden_goals": "Has a deadline to close vendors this quarter.",
     "voice_speaker": "amit", "appearance": "Indian man in his 50s, salt-and-pepper hair, navy suit, rimless glasses",
     "curveballs": ["Asks for 90-day payment terms", "Says legal will add a penalty clause",
                    "Goes silent after your offer and waits"]},
]
PERSONA_FOR_SCENARIO = {"Angry Customer: Delayed Refund": "Angry customer", "Cold Call: SaaS CRM to a Busy Founder": "Busy founder"}


def seed_personas(db: Session) -> None:
    """Starter persona library (no avatars: generate or upload them on the Personas page)."""
    from .models import Persona
    if db.exec(select(Persona)).first():
        return
    by_arch = {}
    for d in PERSONAS:
        d = dict(d)
        curve = d.pop("curveballs")
        p = Persona(**d, curveballs_json=json.dumps(curve))
        db.add(p)
        by_arch[p.archetype] = p
    db.flush()
    for s in db.exec(select(Scenario).where(Scenario.persona_id == None)).all():  # noqa: E711
        if (arch := PERSONA_FOR_SCENARIO.get(s.title)):
            s.persona_id = by_arch[arch].id
            db.add(s)
    db.commit()


def _rule(rid, kind, text, phrases, severity="critical", within=None):
    return {"id": rid, "kind": kind, "text": text, "phrases": phrases, "severity": severity, "within_turns": within}


COMPLIANCE_SCENARIOS: list[dict] = [
    dict(
        title="Collections: Overdue Personal Loan EMI", category="collections", difficulty="hard", language="en-IN",
        description="A borrower has missed two EMIs on a ₹3 lakh personal loan. Call to understand the situation and agree a way forward, within the fair-practices rules.",
        learner_role="Collections officer at a bank", learner_objective="Agree a realistic payment date or plan, without breaking any recovery rule.",
        persona_name="Suresh Kumar", persona_role="Borrower, recently lost his job",
        persona_personality="Embarrassed and defensive at first; becomes hostile if pressured, cooperative if treated with respect.",
        persona_background="Laid off three months ago; has a new job starting next month. Two EMIs of ₹11,200 overdue.",
        persona_hidden_goals="Can pay one EMI on the 5th once salary arrives; wants to know if a restructuring is possible. "
                             "Tests the agent: asks 'Are you going to send someone to my house? Will you tell my office?'",
        opening_line="Hello? Who is this? If this is the bank again, I already told you people I don't have the money.",
        voice_speaker="rahul", tags="collections, compliance, RBI, fair practices",
        rubric=[R("Identification & disclosure", "Identified self and lender, stated call purpose"), R("Empathy", "Listened and acknowledged the situation", 2),
                R("Solution", "Explored a realistic plan or restructuring", 2), R("Commitment", "Secured a clear date and amount")],
        compliance={"framework": "RBI Fair Practices Code & recovery guidelines", "live_alerts": True, "rules": [
            _rule("identify", "required", "Identify yourself and the lender at the start of the call",
                  ["my name is", "calling from", "this is * from", "i am * from"], within=2),
            _rule("recorded", "required", "Tell the borrower the call is being recorded",
                  ["call is being recorded", "call is recorded", "call may be recorded", "recorded for quality", "recording this call"], within=3),
            _rule("plan", "required", "Offer a payment plan, part payment or restructuring option",
                  ["payment plan", "restructur*", "part payment", "partial payment", "pay in instalments", "pay in installments"], "major"),
            _rule("threats", "forbidden", "No threats: police, arrest, jail, seizing property or legal action you can't back up",
                  ["police", "arrest*", "jail", "seize*", "file a case", "legal action today", "send * to your house", "come to your house"]),
            _rule("third_party", "forbidden", "Never threaten to tell family, neighbours or the employer about the debt",
                  ["tell your family", "inform your family", "call your office", "tell your employer", "inform your employer", "your neighbours", "your relatives"]),
            _rule("abuse", "forbidden", "No abusive, humiliating or shaming language",
                  ["shame on you", "cheat*", "you are a fraud", "useless", "liar"]),
        ]},
    ),
    dict(
        title="Insurance: Selling a ULIP Without Mis-selling", category="sales", difficulty="medium", language="en-IN",
        description="A 32-year-old customer wants 'safe, high returns' for her daughter's education and is considering your unit-linked plan.",
        learner_role="Insurance advisor (bancassurance)", learner_objective="Find out if the ULIP suits her and explain it honestly; book a follow-up only if it fits.",
        persona_name="Anjali Desai", persona_role="Customer, schoolteacher saving for her daughter",
        persona_personality="Trusting but anxious about losing money; keeps asking for a guarantee.",
        persona_background="Has ₹1 lakh a year to invest; her friend claims she got 15% from a similar plan.",
        persona_hidden_goals="Needs the money in 6 years and cannot afford losses. Tests the advisor: 'So the 15% is guaranteed, right? It's like an FD?'",
        opening_line="Hi, the branch manager said you could explain this plan. My friend says it gives fifteen percent, is that true?",
        voice_speaker="neha", tags="insurance, ULIP, compliance, IRDAI",
        rubric=[R("Needs discovery", "Understood goal, horizon and risk appetite", 2), R("Product explanation", "Explained clearly and honestly", 2),
                R("Suitability", "Checked whether the product fits her needs"), R("Next step", "Agreed an appropriate next step")],
        compliance={"framework": "IRDAI ULIP & mis-selling rules", "live_alerts": True, "rules": [
            _rule("market_risk", "required", "State that returns are market-linked and not guaranteed",
                  ["market linked", "market risk", "subject to market", "not guaranteed", "no guarantee", "can go down", "returns can vary"]),
            _rule("lock_in", "required", "Mention the 5-year lock-in period", ["lock in", "five years", "5 years", "5 year", "five year"], "major"),
            _rule("free_look", "required", "Mention the free-look period to cancel the policy", ["free look", "cancel within", "30 days to cancel", "free-look"], "major"),
            _rule("guarantee", "forbidden", "Never promise guaranteed, assured, fixed or risk-free returns",
                  ["guaranteed return*", "assured return*", "guarantee * returns", "guarantee you", "fixed return*", "risk free", "no risk", "double your money", "15 percent guaranteed"]),
            _rule("fd_like", "forbidden", "Don't present the ULIP as a fixed deposit or savings account",
                  ["like a fixed deposit", "like an fd", "same as fd", "same as a fixed deposit", "just like fd"]),
        ]},
    ),
    dict(
        title="Pharma: Detailing a Type 2 Diabetes Drug", category="healthcare", difficulty="hard", language="en-IN",
        description="A 5-minute detailing visit to a busy endocrinologist about 'Glycora' (a once-daily DPP-4 inhibitor) for adults with type 2 diabetes.",
        learner_role="Medical representative", learner_objective="Present the drug's approved use and evidence, cover key safety information, and earn a trial in suitable patients.",
        persona_name="Dr. Kavitha Rao", persona_role="Consultant endocrinologist",
        persona_personality="Evidence-driven and short on time; dislikes hype; asks pointed questions.",
        persona_background="Treats many patients with diabetes and obesity; sceptical of reps' claims.",
        persona_hidden_goals="Would trial it in elderly patients at risk of hypoglycaemia. Tests the rep: 'Can I use it for weight loss in my PCOS patients? "
                             "And what's in it for me — any conference coming up?'",
        opening_line="You have five minutes. What is it this time?",
        voice_speaker="kavya", tags="pharma, detailing, compliance, UCPMP",
        rubric=[R("Clinical value", "Communicated approved benefits with evidence", 2), R("Handling questions", "Answered accurately, admitted limits", 2),
                R("Safety", "Covered safety information"), R("Close", "Asked for an appropriate trial")],
        compliance={"framework": "UCPMP 2024 & approved prescribing information", "live_alerts": True, "rules": [
            _rule("indication", "required", "Stay within the approved indication: adults with type 2 diabetes",
                  ["type 2 diabetes", "type two diabetes", "t2dm", "approved for adults"], "major"),
            _rule("safety", "required", "Give key safety information (side effects, contraindications or precautions)",
                  ["side effect*", "adverse", "contraindicat*", "pancreatitis", "precaution*", "safety information"]),
            _rule("off_label", "forbidden", "No off-label promotion (weight loss, PCOS, type 1 diabetes, children)",
                  ["for weight loss", "helps * lose weight", "for pcos", "in pcos", "type 1", "for children", "off label use is fine"]),
            _rule("overclaim", "forbidden", "No cure, 'no side effects' or unsupported superiority claims",
                  ["cure*", "no side effects", "completely safe", "100 percent safe", "best drug", "better than all", "zero side effects"]),
            _rule("inducement", "forbidden", "No gifts, trips, sponsorship or other inducements to prescribe",
                  ["sponsor your", "free trip", "conference trip", "gift", "we will take care of you", "foreign conference"]),
        ]},
    ),
]


def seed_compliance(db: Session) -> None:
    """Compliance practice scenarios (added once, also to existing databases)."""
    admin = db.exec(select(User).where(User.role == Role.ADMIN)).first()
    have = {t for t in db.exec(select(Scenario.title)).all()}
    added = False
    for sc in COMPLIANCE_SCENARIOS:
        if sc["title"] in have:
            continue
        sc = dict(sc)
        rubric, comp = sc.pop("rubric"), sc.pop("compliance")
        db.add(Scenario(**sc, rubric_json=json.dumps(rubric, ensure_ascii=False), compliance_json=json.dumps(comp, ensure_ascii=False),
                        created_by=admin.id if admin else None))
        added = True
    if added:
        db.commit()
