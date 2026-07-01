import os
import json
import random
from typing import Dict, List, Any, TypedDict, Annotated
from operator import add

from langchain_groq import ChatGroq
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.output_parsers import JsonOutputParser, StrOutputParser
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver

from backend.services.problem_bank import PROBLEM_BANK, EASY_KEYS, MEDIUM_KEYS, ALL_KEYS
from backend.config.constants import SECTION_MARKS, GRAND_TOTAL_MARKS

# Initialize Groq LLM through LangChain
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")

# Primary and fallback models
primary_llm = ChatGroq(
    api_key=GROQ_API_KEY,
    model=MODEL,
    temperature=0.7,
    max_tokens=1500
) if GROQ_API_KEY else None

fallback_llm = ChatGroq(
    api_key=GROQ_API_KEY,
    model="llama-3.1-8b-instant",
    temperature=0.7,
    max_tokens=1500
) if GROQ_API_KEY else None

# LLM with fallback
def get_llm(max_tokens: int = 1500):
    """Get LLM with specified max_tokens"""
    if not GROQ_API_KEY:
        raise Exception("GROQ_API_KEY environment variable is not set")
    return ChatGroq(
        api_key=GROQ_API_KEY,
        model=MODEL,
        temperature=0.7,
        max_tokens=max_tokens
    )

def call_ai_with_fallback(prompt: str, max_tokens: int = 1500) -> str:
    """Call AI with automatic fallback on rate limit"""
    try:
        llm = get_llm(max_tokens)
        response = llm.invoke([HumanMessage(content=prompt)])
        return response.content
    except Exception as e:
        error_msg = str(e)
        if "429" in error_msg or "rate_limit" in error_msg.lower() or "limit reached" in error_msg.lower():
            print(f"[WARN] Groq rate limit reached for {MODEL}. Retrying with fallback...")
            try:
                response = fallback_llm.invoke([HumanMessage(content=prompt)])
                return response.content
            except Exception as fallback_err:
                print(f"[ERROR] Groq fallback failed: {fallback_err}")
                raise e
        else:
            raise e

# ==================== Problem Selection ====================
_recently_used = set()

def pick_problems_for_session(exp_level: str = 'mid', coding_count: int = 2) -> list:
    """Pick coding problems based on experience level and requested count"""
    global _recently_used
    
    if exp_level == 'entry':
        pool = EASY_KEYS
    elif exp_level == 'mid':
        pool = ALL_KEYS
    else:
        pool = ALL_KEYS

    coding_count = max(1, min(coding_count, len(pool)))

    def pick_one(pool, exclude=[]):
        exclude_set = _recently_used.union(set(exclude))
        avail = [k for k in pool if k not in exclude_set]
        src = avail if avail else [k for k in pool if k not in exclude]
        return random.choice(src)

    problems = []
    used = []
    for _ in range(coding_count):
        key = pick_one(pool, used)
        used.append(key)
        _recently_used.add(key)
        item = PROBLEM_BANK[key].copy()
        item['key'] = key
        problems.append(item)

    if len(_recently_used) > int(len(ALL_KEYS) * 0.5):
        _recently_used.clear()

    return problems

# ==================== Resume Parsing Chain ====================
def parse_resume_and_generate_questions(resume_text: str, role: str, exp_level: str = 'mid', mcq_count: int = 8, coding_count: int = 2, video_count: int = 6, topics: list = None) -> dict:
    """
    Parse resume and generate interview questions using LangChain.
    Uses a structured chain with JSON output parser.
    """
    mcq_count = max(4, min(20, mcq_count or 8))
    coding_count = max(1, min(5, coding_count or 2))
    video_count = max(1, min(10, video_count or 6))
    topics = topics or []

    coding_problems = pick_problems_for_session(exp_level, coding_count)

    # Create prompt template
    system_message = """You are an expert interview coach. Generate a structured 3-section interview setup based on the resume."""

    topic_line = f"Focus on these topics: {', '.join(topics)}." if topics else ""
    total_questions = mcq_count + coding_count + 1
    coding_descs = []
    for idx, src in enumerate(coding_problems, start=1):
        qid = mcq_count + idx
        desc = src['description'].replace('"', "'")
        coding_descs.append(
            f"Q{qid}: id={qid}, section=2, category=\"coding\", title=\"{src['title']}\", difficulty=\"{src['difficulty']}\", text=\"{desc}\""
        )

    prompt = f"""Resume:
{resume_text[:3500]}

Target role: {role}
Experience level: {exp_level or 'mid'}

{topic_line}

REQUIREMENTS:
- Section 1: EXACTLY {mcq_count} MCQ questions (section:1, category=\"mcq\") -- test conceptual knowledge relevant to the role. Include \"options\" array, \"correctAnswer\" index (0-3), and \"explanation\".
- Section 2: EXACTLY {coding_count} coding questions -- ALREADY PROVIDED BELOW, copy them verbatim as JSON.
- Section 3: EXACTLY 1 initial technical question (section:3, category=\"technical\", difficulty=\"medium\") -- chosen based on their resume skills to start the adaptive verbal interview. This will be the first of {video_count} total video interview questions.

Total: {total_questions} questions. IDs 1-{total_questions}.

CODING QUESTIONS (section 2) -- copy these EXACTLY into your JSON output, do NOT modify them:
{chr(10).join(coding_descs)}

Respond ONLY with valid JSON, no markdown, no backticks:
{{
  "skills": ["skill1","skill2"],
  "experience": [{{"title":"","company":"","duration":""}}],
  "summary": "one sentence summarizing candidate profile",
  "questions": [
    {{"id":1,"section":1,"text":"...","type":"technical","category":"mcq","options":["A","B","C","D"],"correctAnswer":0,"explanation":"..."}},
    ...{mcq_count} MCQ questions with IDs 1-{mcq_count}...,
    ...{coding_count} coding questions with IDs {mcq_count + 1}-{mcq_count + coding_count}...,
    {{"id":{total_questions},"section":3,"type":"technical","category":"technical","text":"The initial technical question...","skill":"Name of the skill tested","targetVideoCount":{video_count}}}
  ]
}}"""

    # Create chain with JSON output parser
    llm = get_llm(max_tokens=4000)
    parser = JsonOutputParser()
    
    chain = llm | parser
    
    try:
        # Invoke chain
        messages = [
            SystemMessage(content=system_message),
            HumanMessage(content=prompt)
        ]
        parsed = chain.invoke(messages)
    except Exception as e:
        # Fallback to string parsing
        print(f"[WARN] JSON parsing failed, using fallback: {e}")
        raw = call_ai_with_fallback(prompt, 4000)
        cleaned = raw.replace("```json", "").replace("```", "").strip()
        
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            import re
            match = re.search(r"\{[\s\S]*\}", cleaned)
            if match:
                parsed = json.loads(match.group(0))
            else:
                raise Exception(f"AI returned invalid JSON")

    # Normalize questions and inject coding problems
    if "questions" in parsed and isinstance(parsed["questions"], list):
        coding_slot = 0
        normalized_qs = []
        for i, q in enumerate(parsed["questions"]):
            section = q.get("section")
            section = int(section) if section is not None else None
            if section not in (1, 2, 3):
                if i < mcq_count:
                    section = 1
                elif i < mcq_count + coding_count:
                    section = 2
                else:
                    section = 3

            category = q.get("category")
            if not category:
                if section == 1:
                    category = "mcq"
                elif section == 2:
                    category = "coding"
                else:
                    category = "technical"

            if section == 2:
                src = coding_problems[coding_slot] if coding_slot < len(coding_problems) else coding_problems[-1]
                coding_slot += 1
                q_item = {
                    "id": q.get("id", i + 1),
                    "section": 2,
                    "text": src["description"],
                    "type": "technical",
                    "category": "coding",
                    "options": None,
                    "correctAnswer": None,
                    "language": None,
                    "explanation": None,
                    "functionSignature": src.get("functionSignature"),
                    "starterCode": src.get("starterCode"),
                    "testCases": src.get("testCases"),
                    "title": src.get("title"),
                    "difficulty": src.get("difficulty"),
                    "constraints": src.get("constraints", []),
                    "examples": src.get("examples", []),
                    "skill": src.get("skill", "General")
                }
            else:
                q_item = {
                    "id": q.get("id", i + 1),
                    "section": section,
                    "text": q.get("text", "Question unavailable"),
                    "type": q.get("type", "technical"),
                    "category": category,
                    "options": q.get("options"),
                    "correctAnswer": q.get("correctAnswer"),
                    "language": q.get("language"),
                    "explanation": q.get("explanation"),
                    "functionSignature": q.get("functionSignature"),
                    "starterCode": q.get("starterCode"),
                    "testCases": q.get("testCases"),
                    "title": q.get("title"),
                    "difficulty": q.get("difficulty", "medium" if section == 3 else None),
                    "constraints": q.get("constraints", []),
                    "examples": q.get("examples", []),
                    "skill": q.get("skill", "General")
                }
            normalized_qs.append(q_item)
        parsed["questions"] = normalized_qs

    # Persist the requested video interview length so subsequent adaptive answers can use it.
    if isinstance(parsed.get("questions"), list):
        for q in parsed["questions"]:
            if int(q.get("section", 1)) == 3:
                q["targetVideoCount"] = video_count
                break

    return parsed

# ==================== LangGraph Adaptive Interview Agent ====================

class AdaptiveInterviewState(TypedDict):
    """State for the adaptive interview agent"""
    interview: Dict[str, Any]
    current_answer: str
    question_index: int
    resume_text: str
    sec3_count: int
    grade: int
    feedback: str
    planning_reasoning: str
    strengths: List[str]
    areas_to_improve: List[str]
    is_complete: bool
    next_question: Dict[str, Any]
    messages: Annotated[List, add]

def grading_agent(state: AdaptiveInterviewState) -> AdaptiveInterviewState:
    """
    Grading Agent: Evaluates candidate's answer and assigns score.
    """
    questions = state["interview"].get("questions", [])
    current_q = questions[state["question_index"]]
    
    prompt = f"""You are a technical interview grading agent.

Current Question: "{current_q['text']}"
Target Skill: "{current_q.get('skill', 'General')}"
Difficulty: "{current_q.get('difficulty', 'medium')}"

Candidate's Answer:
\"\"\"
{state['current_answer']}
\"\"\"

YOUR TASK:
Evaluate the candidate's answer for technical accuracy, depth, and communication.
- Give a score from 0 to 10 (integer).
- Provide concise qualitative feedback (1-2 sentences).
- List 1-2 key strengths.
- List 1-2 areas to improve.

Respond ONLY with valid JSON:
{{
  "grade": 8,
  "feedback": "Clear explanation but missed some details.",
  "strengths": ["Clear definition"],
  "areasToImprove": ["Add more examples"]
}}"""

    llm = get_llm(max_tokens=800)
    parser = JsonOutputParser()
    chain = llm | parser
    
    try:
        result = chain.invoke([HumanMessage(content=prompt)])
    except Exception:
        # Fallback
        result = {"grade": 5, "feedback": "Evaluated", "strengths": [], "areasToImprove": []}
    
    state["grade"] = result.get("grade", 5)
    state["feedback"] = result.get("feedback", "")
    state["strengths"] = result.get("strengths", [])
    state["areas_to_improve"] = result.get("areasToImprove", [])
    
    return state

def planning_agent(state: AdaptiveInterviewState) -> AdaptiveInterviewState:
    """
    Planning Agent: Decides next question based on performance.
    """
    k = state["sec3_count"] + 1
    current_grade = state["grade"]
    interview = state["interview"]
    
    # Build history
    questions = interview.get("questions", [])
    answers = interview.get("answers", [])
    
    history_str = ""
    sec3_answers = []
    for ans in answers:
        q_match = next((q for q in questions if q["text"] == ans["question"]), None)
        if q_match and q_match["section"] == 3:
            sec3_answers.append({"question": q_match, "answer": ans})
    
    for idx, item in enumerate(sec3_answers):
        q = item["question"]
        a = item["answer"]
        history_str += f"""
{idx+1}. Question: "{q['text']}" (Skill: {q.get('skill', 'General')}, Difficulty: {q.get('difficulty', 'medium')})
   Answer: "{a['answer']}"
   Grade: {a.get('grade', 'Pending')}/10
"""

    prompt = f"""You are an interview planning agent.

Role: {interview['role']} ({interview['expLevel']} level)
Current State: Question #{k} out of 6 verbal questions.
Current Grade: {current_grade}/10

History:
{history_str or "No previous questions."}

RULES:
- If k = 5, next question (6th) MUST be behavioral (category: "behavioral", type: "behavioral").
- If k >= 6, interview is complete (set is_complete=true, next_question=null).
- If k < 5, next must be technical:
  - Grade >= 8: Ask harder, more specific follow-up (increase difficulty).
  - Grade < 5: Ask simpler question or pivot to easier skill.
  - Grade 5-7: Medium difficulty follow-up.

Respond ONLY with valid JSON:
{{
  "planning_reasoning": "Candidate aced it; increasing difficulty.",
  "is_complete": false,
  "next_question": {{
    "text": "Next question text here",
    "category": "technical",
    "difficulty": "hard",
    "skill": "Skill Name",
    "transition": "Great answer! Let's explore..."
  }}
}}"""

    llm = get_llm(max_tokens=1000)
    parser = JsonOutputParser()
    chain = llm | parser
    
    try:
        result = chain.invoke([HumanMessage(content=prompt)])
    except Exception:
        # Fallback
        if k >= 6:
            result = {"planning_reasoning": "Interview complete", "is_complete": True, "next_question": None}
        else:
            result = {
                "planning_reasoning": "Continuing interview",
                "is_complete": False,
                "next_question": {
                    "text": "Tell me about a challenging project you worked on.",
                    "category": "technical" if k < 5 else "behavioral",
                    "difficulty": "medium",
                    "skill": "Project Experience",
                    "transition": "Let's move to the next topic."
                }
            }
    
    state["planning_reasoning"] = result.get("planning_reasoning", "")
    state["is_complete"] = result.get("is_complete", False)
    state["next_question"] = result.get("next_question")
    
    return state

def should_continue(state: AdaptiveInterviewState) -> str:
    """Route to end if complete"""
    if state["is_complete"] or state["sec3_count"] >= 6:
        return "end"
    return "continue"

# Build LangGraph workflow
workflow = StateGraph(AdaptiveInterviewState)
workflow.add_node("grading", grading_agent)
workflow.add_node("planning", planning_agent)

workflow.set_entry_point("grading")
workflow.add_edge("grading", "planning")
workflow.add_conditional_edges(
    "planning",
    should_continue,
    {
        "continue": END,
        "end": END
    }
)

# Compile graph
adaptive_graph = workflow.compile()

def run_adaptive_agent_loop(interview: dict, current_answer: str, question_index: int, resume_text: str = "") -> dict:
    """
    Run the adaptive interview agent using LangGraph.
    Combines grading and planning agents in a workflow.
    """
    questions = interview.get("questions", [])
    answers = interview.get("answers", [])
    
    # Calculate section 3 count
    sec3_count = 0
    for ans in answers:
        q_match = next((q for q in questions if q["text"] == ans["question"]), None)
        if q_match and int(q_match.get("section", 1)) == 3:
            sec3_count += 1
    
    # Check if current answer is being re-evaluated
    current_q = questions[question_index]
    ans_idx = next((i for i, a in enumerate(answers) if a["question"] == current_q["text"]), -1)
    if ans_idx >= 0 and answers[ans_idx].get("grade") is not None:
        return {
            "grade": answers[ans_idx]["grade"],
            "feedback": answers[ans_idx].get("feedback", ""),
            "planning_reasoning": "Already evaluated",
            "is_complete": question_index >= len(questions) - 1,
            "next_question": None
        }
    
    # Initialize state
    initial_state = {
        "interview": interview,
        "current_answer": current_answer,
        "question_index": question_index,
        "resume_text": resume_text,
        "sec3_count": sec3_count,
        "grade": 0,
        "feedback": "",
        "planning_reasoning": "",
        "strengths": [],
        "areas_to_improve": [],
        "is_complete": False,
        "next_question": None,
        "messages": []
    }
    
    # Run graph
    try:
        result = adaptive_graph.invoke(initial_state)
    except Exception as e:
        print(f"[ERROR] Adaptive graph failed: {e}")
        # Fallback
        result = {
            "grade": 5,
            "feedback": "Answer evaluated",
            "planning_reasoning": "Continuing interview",
            "strengths": [],
            "areasToImprove": [],
            "is_complete": sec3_count >= 5,
            "next_question": {
                "text": "Could you describe a challenging technical project?",
                "category": "technical" if sec3_count < 5 else "behavioral",
                "difficulty": "medium",
                "skill": "Project Experience",
                "transition": "Let's move forward."
            } if sec3_count < 6 else None
        }
    
    return {
        "grade": result.get("grade", 5),
        "feedback": result.get("feedback", ""),
        "planning_reasoning": result.get("planning_reasoning", ""),
        "strengths": result.get("strengths", []),
        "areasToImprove": result.get("areas_to_improve", []),
        "is_complete": result.get("is_complete", False),
        "next_question": result.get("next_question")
    }

# ==================== Simple Text Generation ====================
def generate_closing(last_answer: str) -> str:
    """Generate closing message using LangChain"""
    prompt = f"""Interviewer closing after candidate's final answer: "{last_answer[:300]}"
Write 2 warm encouraging sentences thanking them for completing the interview. No markdown."""
    
    llm = get_llm(max_tokens=200)
    chain = llm | StrOutputParser()
    
    try:
        return chain.invoke([HumanMessage(content=prompt)])
    except Exception:
        return "Thank you for completing the interview! We appreciate your time and effort."

def generate_follow_up(question: str, answer: str, next_question: str) -> str:
    """Generate follow-up transition (legacy function for non-section-3)"""
    return f"Got it. Let's move to the next question: {next_question}"

# ==================== Evaluation Chain ====================
def evaluate_interview(answers: list, questions: list, role: str, exp_level: str) -> dict:
    """
    Evaluate complete interview using LangChain.
    Calculate marks per section and generate qualitative feedback.
    """
    section_earned = {1: 0, 2: 0, 3: 0}
    
    # Section 1: MCQ
    for idx, q in enumerate(questions):
        sec = int(q.get("section", 1))
        mpq = SECTION_MARKS[sec]["perQuestion"]
        
        ans_obj = next((a for a in answers if a["question"] == q["text"]), None)
        if not ans_obj or not ans_obj.get("answer") or ans_obj["answer"] == "[Skipped]":
            continue
            
        ans_val = ans_obj["answer"]
        
        if sec == 1:
            # MCQ
            correct_ans = q.get("correctAnswer")
            if correct_ans is not None:
                letter = ans_val.split(":")[0].strip().upper()
                idx_ans = ['A', 'B', 'C', 'D'].index(letter) if letter in ['A', 'B', 'C', 'D'] else -1
                if idx_ans == correct_ans:
                    section_earned[1] += mpq
        elif sec == 2:
            # Coding
            passed_all = ":OK]" in ans_val
            is_stub = len(ans_val.replace("[CODE:", "").replace("[STDIN_CODE:", "")) < 30
            if not is_stub and passed_all:
                section_earned[2] += mpq
            elif not is_stub:
                section_earned[2] += int(mpq * 0.5)

    # Section 3: Video/Adaptive
    sec3_grades = []
    for ans in answers:
        q_match = next((q for q in questions if q["text"] == ans["question"]), None)
        if q_match and int(q_match["section"]) == 3:
            grade = ans.get("grade")
            if grade is not None:
                sec3_grades.append(grade)
                
    if sec3_grades:
        avg_grade = sum(sec3_grades) / len(sec3_grades)
        section_earned[3] = round((avg_grade / 10.0) * SECTION_MARKS[3]["total"])
        
    earned_marks = section_earned[1] + section_earned[2] + section_earned[3]
    grand_total = GRAND_TOTAL_MARKS
    
    overall = round((earned_marks / grand_total) * 10, 1)
    s1_score = round((section_earned[1] / SECTION_MARKS[1]["total"]) * 10, 1)
    s2_score = round((section_earned[2] / SECTION_MARKS[2]["total"]) * 10, 1)
    s3_score = round((section_earned[3] / SECTION_MARKS[3]["total"]) * 10, 1)

    # Compile QA history for AI feedback
    answered_qa = []
    for ans in answers:
        if ans.get("answer") and ans["answer"] != "[Skipped]":
            ans_clean = ans["answer"]
            if ans_clean.startswith("[CODE:") or ans_clean.startswith("[STDIN_CODE:"):
                ans_clean = ans_clean.split("]\n", 1)[-1] if "]\n" in ans_clean else ans_clean
            answered_qa.append(f"Q: {ans['question']}\nA: {ans_clean[:300]}")
            
    qa_block = "\n\n".join(answered_qa[:6])
    
    feedback = []
    recommendations = []
    summary = ""
    strengths = []
    areas_to_improve = []

    if qa_block.strip():
        prompt = f"""You are an interview evaluator for a {role} position ({exp_level} level).
The candidate scored {earned_marks}/{grand_total} marks ({overall}/10).
Section scores (0-10 scale): MCQ {s1_score}/10, Coding {s2_score}/10, Verbal {s3_score}/10.

Answered questions sample:
{qa_block}

Give ONLY qualitative feedback. Do NOT suggest any scores.
Respond ONLY in valid JSON:
{{
  "feedback": [{{"type":"good","text":"..."}},{{"type":"improve","text":"..."}}],
  "recommendations": ["tip 1","tip 2","tip 3"],
  "summary": "2-sentence honest summary mentioning they scored {earned_marks}/{grand_total}",
  "strengths": ["Strength 1", "Strength 2"],
  "areasToImprove": ["Area 1", "Area 2"]
}}"""
        
        llm = get_llm(max_tokens=900)
        parser = JsonOutputParser()
        chain = llm | parser
        
        try:
            ai_res = chain.invoke([HumanMessage(content=prompt)])
            feedback = ai_res.get("feedback", [])
            recommendations = ai_res.get("recommendations", [])
            summary = ai_res.get("summary", "")
            strengths = ai_res.get("strengths", [])
            areas_to_improve = ai_res.get("areasToImprove", [])
        except Exception as e:
            print(f"[WARN] Evaluation feedback generation failed: {e}")

    if not summary:
        skipped = sum(1 for a in answers if not a.get("answer") or a["answer"] == "[Skipped]")
        summary = f"Scored {earned_marks}/{grand_total} marks ({overall}/10). {skipped} of {len(answers)} questions were skipped."

    return {
        "overall": min(overall, 10),
        "relevance": min(s1_score, 10),
        "clarity": min(s3_score, 10),
        "depth": min(s2_score, 10),
        "sectionScores": {"mcq": s1_score, "coding": s2_score, "video": s3_score},
        "earnedMarks": earned_marks,
        "grandTotal": grand_total,
        "feedback": feedback,
        "recommendations": recommendations,
        "summary": summary,
        "strengths": strengths,
        "areasToImprove": areas_to_improve,
    }


# ==================== Resume Coaching Chatbot ====================
class ResumeChatState(TypedDict):
    resume_text: str
    messages: List[Dict[str, str]]
    query: str
    response: str


def make_resume_coach_prompt(state: ResumeChatState) -> list:
    """Build the LangChain prompt for resume coaching."""
    system_message = SystemMessage(content="""
You are a senior career coach and resume advisor. The candidate has provided their resume text and is looking for feedback on career strengths, skill gaps, learning priorities, and resume improvement tips.

Your response should:
- Identify strong skills and achievements from the resume when asked.
- Point out weaknesses or missing skills relevant to the target role and career growth.
- Recommend concrete learning topics, resources, and skill improvements.
- Suggest resume improvements: wording, structure, focus, metrics, and clarity.
- Answer follow-up questions based on the existing chat history.
- If the user asks something unrelated to their resume, answer that question normally using your general knowledge.
- Only use the resume details when the user explicitly asks about their resume, skills, experience, job search, or job applications.
- Do not make up resume details for unrelated questions.
- If the user says something like "hi", "what's the weather", or "do you know about X?", answer normally without referencing the resume.
- Be positive, actionable, and specific.
""")

    def query_mentions_resume(query: str) -> bool:
        terms = [
            'resume', 'cv', 'career', 'skills', 'experience', 'job', 'application', 'interview',
            'portfolio', 'background', 'work history', 'strong points', 'weaknesses', 'strengths',
            'skills to learn', 'cover letter', 'hiring', 'recruiter', 'job search'
        ]
        q = query.lower()
        return any(term in q for term in terms)

    history_messages = []
    for msg in state["messages"]:
        if msg.get("role") == "assistant":
            history_messages.append(AIMessage(content=msg.get("content", "")))
        else:
            history_messages.append(HumanMessage(content=msg.get("content", "")))

    if query_mentions_resume(state['query']):
        resume_section = (
            "Resume:\n"
            """
"""
            + state['resume_text'][:3200] +
            "\n"
            """
"""
        )
        query_text = f"{state['query']}\n\n{resume_section}"
    else:
        resume_section = (
            "Resume details are available for later questions, but do not use the resume unless the user asks specifically about resume, skills, experience, career, or job search.\n"
            "If the user's question is unrelated to their resume, answer normally based on your general knowledge.\n"
        )
        query_text = f"{state['query']}\n\n{resume_section}"

    human_query = HumanMessage(content=query_text)

    messages = [system_message] + history_messages + [human_query]
    return messages


def resume_coach_agent(state: ResumeChatState) -> ResumeChatState:
    """LangGraph node that generates the resume coaching message."""
    messages = make_resume_coach_prompt(state)
    llm = get_llm(max_tokens=1200)

    try:
        response = llm.invoke(messages)
        state["response"] = response if isinstance(response, str) else getattr(response, "content", str(response))
    except Exception as e:
        print(f"[WARN] Resume coach GPT failed: {e}")
        state["response"] = call_ai_with_fallback("\n".join([m.content for m in messages if hasattr(m, 'content')]), max_tokens=1200)

    return state


resume_coach_workflow = StateGraph(ResumeChatState)
resume_coach_workflow.add_node("coach", resume_coach_agent)
resume_coach_workflow.set_entry_point("coach")
resume_coach_graph = resume_coach_workflow.compile()


def run_resume_coach_chat(resume_text: str, messages: list, query: str) -> str:
    """Run the resume coach conversation using LangGraph and LangChain."""
    if not query or not query.strip():
        query = (
            "Please review my resume and provide a structured response with: strengths, weaknesses, skill gaps, "
            "recommendations for what to learn next, and concrete resume improvement tips."
        )

    state: ResumeChatState = {
        "resume_text": resume_text,
        "messages": messages or [],
        "query": query.strip(),
        "response": ""
    }

    result = resume_coach_graph.invoke(state)
    return result.get("response", "I could not generate a response right now. Please try again later.")


def generate_resume_summary(resume_text: str) -> dict:
    """Generate a structured summary (strengths, weaknesses, skillsToLearn) from resume text."""
    prompt = f"""
You are a concise career analyst. Read the resume and return JSON with three keys: strengths (array of short strings), weaknesses (array of short strings), skillsToLearn (array of short strings). Be specific and list 3 items each.

Resume:
""" + resume_text[:4000] + """

Respond ONLY with valid JSON.
"""

    def parse_summary(raw_output: str) -> dict:
        cleaned = raw_output.replace("```json", "").replace("```", "").strip()
        try:
            parsed = json.loads(cleaned)
            return {
                "strengths": parsed.get("strengths", []) if isinstance(parsed, dict) else [],
                "weaknesses": parsed.get("weaknesses", []) if isinstance(parsed, dict) else [],
                "skillsToLearn": parsed.get("skillsToLearn", []) if isinstance(parsed, dict) else []
            }
        except json.JSONDecodeError:
            import re
            match = re.search(r"\{[\s\S]*\}", cleaned)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                    return {
                        "strengths": parsed.get("strengths", []) if isinstance(parsed, dict) else [],
                        "weaknesses": parsed.get("weaknesses", []) if isinstance(parsed, dict) else [],
                        "skillsToLearn": parsed.get("skillsToLearn", []) if isinstance(parsed, dict) else []
                    }
                except json.JSONDecodeError:
                    pass
            return {"strengths": [], "weaknesses": [], "skillsToLearn": []}

    llm = get_llm(max_tokens=800)
    parser = JsonOutputParser()
    chain = llm | parser

    try:
        res = chain.invoke([HumanMessage(content=prompt)])
        if isinstance(res, dict):
            return {
                "strengths": res.get("strengths", []),
                "weaknesses": res.get("weaknesses", []),
                "skillsToLearn": res.get("skillsToLearn", [])
            }
        return parse_summary(str(res))
    except Exception as e:
        print(f"[WARN] Resume summary generation failed: {e}")
        raw = call_ai_with_fallback(prompt, 800)
        return parse_summary(raw)
