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
    ensure_admin_role,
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

# ============================================================
# Interface styling (loaded before login so every page gets the same theme)
# ============================================================

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
    :root { color-scheme: dark; }
    .stApp { background: radial-gradient(circle at 15% 10%, #282044 0, transparent 32%), #101018; color: #f5f3ff; font-family: 'Inter', sans-serif; }
    .block-container { max-width: 1120px; padding-top: 2rem; padding-bottom: 3rem; }
    [data-testid="stSidebar"] { background: linear-gradient(180deg, #191624 0%, #12111a 100%); border-right: 1px solid #302941; }
    [data-testid="stSidebar"] .block-container { padding-top: 1.8rem; }
    h1, h2, h3 { letter-spacing: -0.6px; }
    .brand-row { display:flex; align-items:center; gap:12px; margin: 0 0 18px 0; }
    .brand-mark { width:48px; height:48px; border-radius:16px; display:flex; align-items:center; justify-content:center; font-size:26px; color:#fff; background:linear-gradient(135deg,#a78bfa,#6366f1); box-shadow:0 8px 28px #8b5cf644; }
    .brand-name { font-size:22px; font-weight:800; color:#f5f3ff; letter-spacing:-.7px; }
    .brand-sub { color:#aaa2bd; font-size:12px; margin-top:2px; }
    .login-wrap { max-width: 570px; margin: 7vh auto 0 auto; padding: 38px 40px; border:1px solid #39304d; border-radius:26px; background:linear-gradient(145deg,#211c30ee,#171621f2); box-shadow:0 24px 80px #0007; text-align:center; }
    .login-icon { width:82px; height:82px; margin:0 auto 18px auto; display:flex; align-items:center; justify-content:center; border-radius:26px; font-size:42px; background:linear-gradient(135deg,#a78bfa,#6366f1); box-shadow:0 12px 36px #8b5cf655; }
    .login-title { font-size:34px; font-weight:800; letter-spacing:-1.2px; color:#fff; margin:0 0 8px 0; }
    .login-copy { color:#b8b1c8; font-size:15px; line-height:1.7; margin:0 auto 18px auto; max-width:410px; }
    .login-note { color:#928aa5; font-size:12px; margin-top:14px; }
    .hero { text-align:center; padding:34px 0 24px 0; }
    .hero h1 { font-size:clamp(34px,5vw,48px); font-weight:800; letter-spacing:-1.8px; background:linear-gradient(90deg,#fff,#c4b5fd); -webkit-background-clip:text; -webkit-text-fill-color:transparent; }
    .hero p { color:#aaa2bd; font-size:16px; }
    .stTextArea textarea, .stTextInput input { background:#1c1a27 !important; color:#f5f3ff !important; border:1px solid #3a334b !important; border-radius:13px !important; }
    .stSelectbox div[data-baseweb="select"] > div { background:#1c1a27; border-color:#3a334b; color:#fff; border-radius:12px; }
    .stButton > button, .stDownloadButton > button { border-radius:12px; font-weight:700; padding: .72rem 1rem; transition: all .2s ease; }
    .stButton > button { background:linear-gradient(100deg,#a78bfa,#818cf8); color:#171322; border:0; }
    .stButton > button:hover { background:linear-gradient(100deg,#c4b5fd,#a5b4fc); color:#171322; border:0; transform:translateY(-1px); }
    .stDownloadButton > button { background:#272333; color:#f5f3ff; border:1px solid #49405e; }
    [data-testid="stFileUploader"] { background:#1c1a27; border:1px dashed #62557d; border-radius:14px; padding:10px; }
    [data-testid="stMetric"] { background:linear-gradient(145deg,#211c30,#191724); border:1px solid #39304d; padding:18px 20px; border-radius:18px; }
    [data-testid="stExpander"] { border:1px solid #39304d; border-radius:14px; }
    hr { border-color:#342d43; }
    </style>
    """,
    unsafe_allow_html=True,
)


API_KEY = st.secrets.get("GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip().lower()

# The .env value overrides this default model.
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")

# ============================================================
# Database + Google OAuth authentication
# ============================================================

init_db()

if not st.user.is_logged_in:
    left, center, right = st.columns([1, 2, 1])
    with center:
        st.markdown(
            """
            <div class="login-wrap">
                <div class="login-icon">✧</div>
                <div class="login-title">GenAI Studio</div>
                <p class="login-copy">A little creativity, powered by AI. Transform your documents and ideas into polished content in just a few clicks.</p>
                <div class="login-note">YOUR CREATIVE WORKSPACE</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.button(
            "✦  Continue with Google",
            on_click=st.login,
            args=["google"],
            use_container_width=True,
        )
        st.caption("Secure sign-in · Your workspace is just one step away")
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


if ADMIN_EMAIL and google_email.strip().lower() == ADMIN_EMAIL:
    ensure_admin_role(ADMIN_EMAIL)

    current_user = get_or_create_google_user(
        google_sub=google_sub,
        name=google_name,
        email=google_email,
    )


# Prevent one signed-in user's previous output remaining visible after account switch.
active_user_key = f"active_user_id_{current_user['id']}"
if st.session_state.get("active_user_id") != current_user["id"]:
    st.session_state.clear()
    st.session_state["active_user_id"] = current_user["id"]

# ============================================================
# Sidebar navigation and account details
# ============================================================

st.sidebar.markdown(
    "<div class='brand-row'><div class='brand-mark'>✧</div><div><div class='brand-name'>GenAI Studio</div><div class='brand-sub'>CONTENT MAGIC, MADE SIMPLE</div></div></div>",
    unsafe_allow_html=True,
)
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
    st.markdown("<div class='brand-row'><div class='brand-mark'>✧</div><div><div class='brand-name'>Admin Dashboard</div><div class='brand-sub'>OVERVIEW & USER MANAGEMENT</div></div></div>", unsafe_allow_html=True)
    if current_user["role"] != "admin":
        st.error("You are not authorized to view this page.")
        st.stop()
    all_users = get_all_users()
    st.metric("Registered users", len(all_users))
    st.subheader("Registered accounts")
    st.dataframe(all_users, use_container_width=True, hide_index=True)
    st.stop()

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
        ✧ GenAI Studio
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
