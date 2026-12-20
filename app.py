import os
import time

import streamlit as st
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pypdf import PdfReader
from docx import Document

from database import (
    init_db,
    get_or_create_google_user,
    save_generation,
    get_user_history,
    get_user_profile,
    update_user_profile,
    get_all_users,
)

# ============================================================
# GenAI Studio — Content Transformation Platform
# ============================================================

load_dotenv(override=True)

st.set_page_config(
    page_title="GenAI Studio",
    page_icon="✦",
    layout="wide",
)

API_KEY = os.getenv("GEMINI_API_KEY")

# The .env value overrides this default model.
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")

# ============================================================
# Database + Google OAuth authentication
# ============================================================

init_db()

if not st.user.is_logged_in:
    st.title("✦ GenAI Studio")
    st.subheader("Welcome to your AI Content Platform")
    st.write("Sign in with Google to access your workspace.")
    st.button(
        "Continue with Google",
        on_click=st.login,
        args=["google"],
        use_container_width=True,
    )
    st.stop()

google_sub = st.user.get("sub")
google_email = st.user.get("email")
google_name = st.user.get("name") or google_email

# Require Google's verified email claim before linking the account to the DB.
email_verified = st.user.get("email_verified", False)
if not google_sub or not google_email or not email_verified:
    st.error("Google did not return a verified account. Please sign out and try again.")
    st.button("Sign out", on_click=st.logout)
    st.stop()

try:
    current_user = get_or_create_google_user(
        google_sub=google_sub,
        name=google_name,
        email=google_email,
    )
except Exception as error:
    st.error(f"Could not connect your Google account to the database: {error}")
    st.stop()

# Prevent one signed-in user's previous output remaining visible after account switch.
active_user_key = f"active_user_id_{current_user['id']}"
if st.session_state.get("active_user_id") != current_user["id"]:
    st.session_state.clear()
    st.session_state["active_user_id"] = current_user["id"]

# ============================================================
# Sidebar navigation and account details
# ============================================================

st.sidebar.title("✦ GenAI Studio")
st.sidebar.caption(current_user["email"])
st.sidebar.caption(f"Account type: {current_user['role'].title()}")

pages = ["Workspace", "History", "Profile"]
if current_user["role"] == "admin":
    pages.append("Admin")

selected_page = st.sidebar.radio("Navigation", pages)
st.sidebar.button("Logout", on_click=st.logout, use_container_width=True)

if selected_page == "History":
    st.title("Generation History")
    history_items = get_user_history(current_user["id"])
    if not history_items:
        st.info("You have not generated any content yet.")
    else:
        for item in history_items:
            with st.expander(
                f"{item['output_format']} · {item['created_at']}"
            ):
                st.text_area(
                    "Generated content",
                    value=item["generated_content"],
                    height=220,
                    key=f"history_{item['id']}",
                )
                st.download_button(
                    "Download",
                    data=item["generated_content"],
                    file_name=f"generation_{item['id']}.md",
                    mime="text/markdown",
                    key=f"download_history_{item['id']}",
                )
    st.stop()

if selected_page == "Profile":
    st.title("My Profile")
    profile = get_user_profile(current_user["id"])
    st.text_input("Google account email", value=profile["email"], disabled=True)
    updated_name = st.text_input("Display name", value=profile["name"])
    st.caption(f"Member since: {profile['created_at']}")
    if st.button("Save profile"):
        if update_user_profile(current_user["id"], updated_name):
            st.success("Profile updated.")
            st.rerun()
        else:
            st.warning("Please enter a valid name.")
    st.stop()

if selected_page == "Admin":
    st.title("Admin Dashboard")
    if current_user["role"] != "admin":
        st.error("You are not authorized to view this page.")
        st.stop()
    all_users = get_all_users()
    st.metric("Registered users", len(all_users))
    st.dataframe(all_users, use_container_width=True, hide_index=True)
    st.stop()

# ============================================================
# Interface styling
# ============================================================

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

    .stApp {
        background: #101014;
        color: #f5f5f5;
        font-family: 'Inter', sans-serif;
    }

    .block-container {
        max-width: 1100px;
        padding-top: 2rem;
    }

    .hero {
        text-align: center;
        padding: 35px 0;
    }

    .hero h1 {
        font-size: 44px;
        font-weight: 600;
        letter-spacing: -1.5px;
    }

    .hero p {
        color: #a1a1aa;
        font-size: 16px;
    }

    .stTextArea textarea {
        background: #1c1c22 !important;
        color: #f5f5f5 !important;
        border: 1px solid #373740 !important;
        border-radius: 12px !important;
    }

    .stSelectbox div[data-baseweb="select"] > div {
        background: #1c1c22;
        border-color: #373740;
        color: white;
    }

    .stButton > button {
        background: #c4b5fd;
        color: #171717;
        border: none;
        border-radius: 10px;
        font-weight: 600;
        padding: 12px;
    }

    .stButton > button:hover {
        background: #ddd6fe;
        color: #171717;
    }

    .stDownloadButton > button {
        background: #27272f;
        color: white;
        border: 1px solid #40404a;
        border-radius: 10px;
    }

    [data-testid="stFileUploader"] {
        background: #1c1c22;
        border: 1px dashed #40404a;
        border-radius: 12px;
        padding: 10px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ============================================================
# Gemini client
# ============================================================

@st.cache_resource
def get_gemini_client(api_key):
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=300_000,  # 90 seconds, in milliseconds
        ),
    )


# ============================================================
# Document extraction
# ============================================================

def extract_document(uploaded_file):
    if uploaded_file is None:
        return ""

    filename = uploaded_file.name.lower()

    if filename.endswith(".txt"):
        return uploaded_file.getvalue().decode(
            "utf-8",
            errors="ignore",
        )

    if filename.endswith(".pdf"):
        reader = PdfReader(uploaded_file)
        return "\n".join(
            page.extract_text() or ""
            for page in reader.pages
        )

    if filename.endswith(".docx"):
        document = Document(uploaded_file)
        return "\n".join(
            paragraph.text
            for paragraph in document.paragraphs
            if paragraph.text.strip()
        )

    return ""


# ============================================================
# Generate content using Gemini Interactions API
# ============================================================

def generate_content(source, output_format, instructions):
    client = get_gemini_client(API_KEY)

    extra_instructions = (
        instructions.strip()
        or "Use your best judgment."
    )

    prompt = f"""
You are a content transformation assistant.

Task: Create the requested output using the source material.
Requested output format: {output_format}

Additional user instructions:
{extra_instructions}

Rules:
- Perform the task; do not merely describe or repeat the task.
- Preserve the source's meaning and important details.
- Do not invent facts, qualifications, work experience, or statistics.
- Return only the finished content.

SOURCE MATERIAL:
{source}
"""

    response = client.interactions.create(
        model=MODEL_NAME,
        input=prompt,
        generation_config={
            "thinking_level": "low",
        },
    )

    result = response.output_text

    if not result or not result.strip():
        raise RuntimeError("Gemini returned an empty response.")

    return result.strip()


# ============================================================
# App header
# ============================================================

st.markdown(
    """
    <div style="
        color: #c4b5fd;
        font-family: Inter, sans-serif;
        font-size: 22px;
        font-weight: 700;
        letter-spacing: 0.5px;
        margin: 0 0 28px 0;
        text-align: left;
    ">
        ✦ GenAI Studio
    </div>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="hero">
        <h1>Transform your content.</h1>
        <p>
            Turn your documents and ideas into meaningful content
            with the power of generative AI.
        </p>
    </div>
    """,
    unsafe_allow_html=True,
)

# ============================================================
# Source material
# ============================================================

st.subheader("Source material")

uploaded_file = st.file_uploader(
    "Upload your document",
    type=["pdf", "docx", "txt"],
)

if uploaded_file is not None:
    signature = (uploaded_file.name, uploaded_file.size)

    if st.session_state.get("uploaded_file_signature") != signature:
        try:
            extracted = extract_document(uploaded_file)

            st.session_state["source_text_input"] = extracted
            st.session_state["uploaded_file_signature"] = signature

            st.session_state["upload_message"] = (
                f"Document loaded: {uploaded_file.name}"
                if extracted.strip()
                else "No readable text was found in this document."
            )

        except Exception as error:
            st.session_state["source_text_input"] = ""
            st.session_state["uploaded_file_signature"] = signature
            st.session_state["upload_message"] = (
                f"Could not read document: {error}"
            )

if st.session_state.get("upload_message"):
    message = st.session_state["upload_message"]

    if message.startswith("Document loaded:"):
        st.success(message)
    else:
        st.warning(message)

source_text = st.text_area(
    "Enter your content",
    placeholder="Paste your text, ideas, or document content here...",
    height=220,
    key="source_text_input",
)

# ============================================================
# Transformation settings
# ============================================================

st.divider()
st.subheader("Content transformation")

output_format = st.selectbox(
    "Choose your output format",
    [
        "Custom Transformation",
        "Professional Summary",
        "Detailed Article",
        "LinkedIn Post",
        "Instagram Caption",
        "Presentation Outline",
        "Poster Content",
        "Video Script",
        "Email",
        "Study Notes",
    ],
)

instructions = st.text_area(
    "Additional instructions",
    placeholder="Specify tone, audience, length, or other requirements...",
    height=100,
)

# ============================================================
# Generate button
# ============================================================

if st.button("✦ Generate Content", use_container_width=True):
    if not API_KEY:
        st.error(
            "Gemini API key is missing. "
            "Add GEMINI_API_KEY to your .env file."
        )

    elif not source_text.strip():
        st.warning("Please upload a document or enter some content.")

    else:
        started = time.time()

        try:
            with st.spinner("Waiting for Gemini…"):
                result = generate_content(
                    source=source_text,
                    output_format=output_format,
                    instructions=instructions,
                )

            st.session_state["result"] = result
            save_generation(
                user_id=current_user["id"],
                source_content=source_text,
                output_format=output_format,
                generated_content=result,
            )
            st.session_state["generation_time"] = (
                time.time() - started
            )

            st.success(
                f"Generated in "
                f"{st.session_state['generation_time']:.1f} seconds."
            )

        except Exception as error:
            st.error(
                f"Generation failed after "
                f"{time.time() - started:.1f} seconds."
            )
            st.code(str(error))

# ============================================================
# Results workspace
# ============================================================

if st.session_state.get("result"):
    st.divider()
    st.subheader("Generated content")

    edited_result = st.text_area(
        "Edit your content",
        value=st.session_state["result"],
        height=400,
        key="generated_result_editor",
    )

    st.session_state["result"] = edited_result

    st.download_button(
        "Download Content",
        data=edited_result,
        file_name="transformed_content.md",
        mime="text/markdown",
        use_container_width=True,
    )

st.caption("GenAI Studio · Content Transformation Workspace")
