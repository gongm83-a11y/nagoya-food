import re
import urllib.parse

import pandas as pd
import requests
import streamlit as st
from streamlit_gsheets import GSheetsConnection

st.set_page_config(
    page_title="나고야 찐맛집 판독기",
    page_icon="🍱",
    layout="centered",
    initial_sidebar_state="collapsed",
)

conn = st.connection("gsheets", type=GSheetsConnection)

COLS = ["category", "name", "area", "tabelog", "google", "reviews",
        "price", "tags", "tip", "query", "tabelog_query", "visited"]
AREAS = ["전체", "사카에", "나고야역", "오스", "아츠타/기타"]
SYNONYMS = {
    "ラーメン": "라멘", "ramen": "라멘", "寿司": "스시", "sushi": "스시",
    "うなぎ": "장어", "ひつまぶし": "히츠마부시", "味噌カツ": "미소카츠",
    "焼肉": "야키니쿠", "焼き鳥": "야키토리", "うどん": "우동",
}
CATEGORY_ALIAS = {"스시": "스시/해산물", "미소카츠/덮밥": "미소카츠(돈카츠)", "장어": "히츠마부시(장어)"}


def normalize_area(area):
    area = str(area).strip()
    if area in AREAS[1:]:
        return area
    if "나고야역" in area:
        return "나고야역"
    if "사카에" in area:
        return "사카에"
    if "오스" in area:
        return "오스"
    return "아츠타/기타"


def normalize_category(cat):
    cat = str(cat).strip()
    return CATEGORY_ALIAS.get(cat, cat)


def parse_visited(series):
    return series.astype(str).str.strip().str.lower().isin(["true", "1", "yes", "1.0", "y"])


@st.cache_data(ttl=3600)
def search_google_places_live(keyword: str, area: str = "Nagoya"):
    api_key = st.secrets.get("PLACES_API_KEY", "")
    if not api_key:
        return pd.DataFrame(), "secrets.toml에 PLACES_API_KEY가 설정되지 않았습니다."

    url = "https://places.googleapis.com/v1/places:searchText"
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": (
            "places.displayName,places.rating,places.userRatingCount,"
            "places.formattedAddress,places.priceLevel"
        ),
    }
    search_area = "" if area == "전체" else area
    query_text = f"{keyword} {search_area} Nagoya restaurant"
    payload = {"textQuery": query_text, "languageCode": "ko", "maxResultCount": 8}
    price_map = {
        "PRICE_LEVEL_INEXPENSIVE": "¥1,000~2,000",
        "PRICE_LEVEL_MODERATE": "¥2,000~4,000",
        "PRICE_LEVEL_EXPENSIVE": "¥4,000~8,000",
        "PRICE_LEVEL_VERY_EXPENSIVE": "¥8,000+",
    }
    rows = []
    try:
        res = requests.post(url, headers=headers, json=payload, timeout=8)
        data = res.json()
        if "error" in data:
            return pd.DataFrame(), f"Google API 오류: {data['error'].get('message', '')}"
        for p in data.get("places", []):
            name = p.get("displayName", {}).get("text", "이름 없음")
            rating = float(p.get("rating", 0.0))
            reviews = int(p.get("userRatingCount", 0))
            addr = p.get("formattedAddress", "Nagoya")
            p_level = price_map.get(p.get("priceLevel", ""), "현지 가격 확인")
            if rating >= 3.9 and reviews >= 20:
                rows.append({
                    "category": normalize_category(keyword),
                    "name": name,
                    # 지역 선택지에 없는 값(나고야 시내)을 넣으면 필터에서 탈락하므로 정규화
                    "area": normalize_area(area) if area != "전체" else "아츠타/기타",
                    "tabelog": 0.0,
                    "google": rating,
                    "reviews": reviews,
                    "price": p_level,
                    "tags": "실시간API검색, 구글고평점",
                    "tip": f"주소: {addr}",
                    "query": f"{name} {addr}",
                    "tabelog_query": f"{name} 名古屋",
                    "visited": False,
                })
    except Exception as e:
        return pd.DataFrame(), f"네트워크 오류: {e}"
    return pd.DataFrame(rows), None


def get_default_restaurants():
    return pd.DataFrame([
        {"category": "히츠마부시(장어)", "name": "히츠마부시 빈쵸 라시크점", "area": "사카에", "tabelog": 3.58, "google": 4.3, "reviews": 1250, "price": "¥4,000~5,000", "tags": "현지인인기, 웨이팅필수, 바삭한식감", "tip": "관서식 숯불 직화 구이. 11시 오픈런 또는 15시 애매한 시간 방문 추천", "query": "Hitsumabushi Bincho Lachic Nagoya", "tabelog_query": "ひつまぶし 備長 ラシック店", "visited": False},
        {"category": "히츠마부시(장어)", "name": "아츠타 호라이켄 본점", "area": "아츠타/기타", "tabelog": 3.74, "google": 4.4, "reviews": 4600, "price": "¥4,500~6,000", "tags": "타베로그백명점, 원조, 대기표발권", "tip": "오전에 미리 가서 대기표 받고 아츠타 신궁 산책 후 입장 추천", "query": "Atsuta Horaiken Honten Nagoya", "tabelog_query": "あつた蓬莱軒 本店", "visited": False},
        {"category": "미소카츠(돈카츠)", "name": "쿠로부타야 라무치이", "area": "사카에", "tabelog": 3.56, "google": 4.4, "reviews": 1850, "price": "¥1,500~2,500", "tags": "파듬뿍, 현지인맛집, 가성비", "tip": "수북한 파와 진한 미소 소스의 조화. 사카에역 도보권", "query": "Kurobutaya Ramuchii Nagoya", "tabelog_query": "黒豚屋 らむちぃ", "visited": False},
        {"category": "테바사키(닭날개)", "name": "테바사키 무츠미 본점", "area": "사카에", "tabelog": 3.51, "google": 4.3, "reviews": 480, "price": "¥2,000~3,500", "tags": "현지인이자카야, 후추향, 생맥주필수", "tip": "후추 향이 강하고 짭조름해 맥주 안주로 최고", "query": "Tebasaki Mutsumi Sakae Nagoya", "tabelog_query": "手羽先 むつみ 本店", "visited": False},
        {"category": "야키니쿠/호르몬", "name": "야키니쿠 호르몬 세이고 사카에점", "area": "사카에", "tabelog": 3.54, "google": 4.3, "reviews": 680, "price": "¥3,500~5,000", "tags": "호텔도보4분, 양절반가격절반, 타베로그백명점계열", "tip": "APA 사카에 기타 인근. 직원이 직접 구워주는 가성비 최고 야키니쿠", "query": "焼肉ホルモン せいご 栄店 名古屋", "tabelog_query": "焼肉ホルモン せいご 栄店", "visited": False},
        {"category": "라멘/마제소바", "name": "멘야 하나비 타카바타 본점", "area": "나고야역/기타", "tabelog": 3.72, "google": 4.3, "reviews": 2350, "price": "¥1,000~1,500", "tags": "타베로그백명점, 대만마제소바원조", "tip": "면 다 먹고 무료 밥(오이와케밥) 비벼 먹기 필수", "query": "Menya Hanabi Takabata Honten Nagoya", "tabelog_query": "麺屋はなび 高畑本店", "visited": False},
    ])


def build_action_links(google_query: str, tabelog_query: str):
    g_enc = urllib.parse.quote(google_query)
    t_enc = urllib.parse.quote(tabelog_query)
    map_search = f"https://google.com/maps/search/?api=1&query={g_enc}"
    map_dir = f"https://google.com/maps/dir/?api=1&destination={g_enc}&travelmode=transit"
    tabelog_url = f"https://tabelog.com/rstLst/?vs=1&sa=&sk={t_enc}&sw={t_enc}"
    return map_search, map_dir, tabelog_url


def save_to_sheet():
    """시트 저장. 성공 True, 실패하면 오류 표시 후 False."""
    try:
        conn.update(worksheet="restaurants",
                    data=st.session_state.restaurants.reindex(columns=COLS, fill_value=""))
        st.session_state.dirty = False
        return True
    except Exception as e:
        st.error(f"시트 저장 실패 ('restaurants' 탭 존재 여부 확인): {e}")
        return False


if "restaurants" not in st.session_state:
    try:
        df = conn.read(worksheet="restaurants", ttl=600)
        if df is None or df.empty:
            df = get_default_restaurants()
    except Exception:
        df = get_default_restaurants()
    df = df.reindex(columns=COLS, fill_value="")
    df["tabelog"] = pd.to_numeric(df["tabelog"], errors="coerce").fillna(0.0)
    df["google"] = pd.to_numeric(df["google"], errors="coerce").fillna(0.0)
    df["reviews"] = pd.to_numeric(df["reviews"], errors="coerce").fillna(0).astype(int)
    # "FALSE" 문자열을 astype(bool)하면 True가 되는 버그 방지
    df["visited"] = parse_visited(df["visited"])
    df["area"] = df["area"].apply(normalize_area)
    df["category"] = df["category"].apply(normalize_category)
    st.session_state.restaurants = df.reset_index(drop=True)
    st.session_state.dirty = False

st.title("🍱 나고야 찐맛집 판독기")
st.caption("메뉴 검색 → 현지 평점 비교 → 대중교통 길찾기 원스톱")
if st.session_state.get("dirty"):
    st.warning("저장 안 된 변경사항이 있어요. 아래 저장 버튼을 눌러주세요.")

df = st.session_state.restaurants

with st.container(border=True):
    st.markdown("##### 🔍 1단계: 먹고 싶은 메뉴 찾기")
    c1, c2 = st.columns([0.65, 0.35])
    search_keyword = c1.text_input(
        "메뉴 또는 가게명 입력",
        placeholder="예: 스시, 우동, 야키토리, 장어...",
        label_visibility="collapsed",
    )
    sel_area = c2.selectbox("지역", AREAS, label_visibility="collapsed")
    preset_cats = ["전체"] + sorted(df["category"].dropna().unique().tolist())
    sel_cat = st.radio("카테고리 빠른 선택", preset_cats, horizontal=True, label_visibility="collapsed")

kw_raw = search_keyword.strip()
kw = SYNONYMS.get(kw_raw.lower(), kw_raw)


def keyword_mask(frame):
    if not kw:
        return pd.Series(True, index=frame.index)
    pattern = re.escape(kw)
    return (
        frame["category"].astype(str).str.contains(pattern, case=False, na=False)
        | frame["name"].astype(str).str.contains(pattern, case=False, na=False)
        | frame["tags"].astype(str).str.contains(pattern, case=False, na=False)
        | frame["tip"].astype(str).str.contains(pattern, case=False, na=False)
    )


filtered = df.copy()
if sel_cat != "전체":
    filtered = filtered[filtered["category"] == sel_cat]
if sel_area != "전체":
    filtered = filtered[filtered["area"] == sel_area]
filtered = filtered[keyword_mask(filtered)]

# 필터 조합 때문에 0곳인 경우 원인 안내
if kw and filtered.empty:
    only_kw = df[keyword_mask(df)]
    if not only_kw.empty:
        st.info(f"검색어 '{kw_raw}'로는 {len(only_kw)}곳이 있지만 지역/카테고리 필터와 겹쳐 0곳이에요. 필터를 '전체'로 바꿔보세요.")

if kw and len(filtered) < 2:
    st.warning(f"저장된 리스트에 **'{kw_raw}'** 맛집이 부족합니다. Google Places API로 나고야 현지 고평점 식당을 바로 찾아올까요?")
    if st.button(f"🌐 '{kw_raw}' 나고야 현지 맛집 실시간 검색하기", use_container_width=True, type="primary"):
        with st.spinner("구글맵 현지 고평점 식당을 분석 중입니다..."):
            live_df, err_msg = search_google_places_live(kw, sel_area)
            if err_msg:
                st.error(err_msg)
            elif not live_df.empty:
                before = len(st.session_state.restaurants)
                merged = pd.concat([st.session_state.restaurants, live_df], ignore_index=True)
                merged["_norm"] = merged["name"].astype(str).str.replace(r"[\s・·\-_()（）]", "", regex=True).str.lower()
                merged = merged.drop_duplicates(subset=["_norm"]).drop(columns="_norm").reset_index(drop=True)
                st.session_state.restaurants = merged
                st.session_state.dirty = True
                st.success(f"현지 검증 맛집 {len(merged) - before}곳을 리스트에 추가했습니다! 아래 저장 버튼으로 시트에 저장하세요.")
                st.rerun()
            else:
                st.info("조건(별점 3.9 이상, 리뷰 20개 이상)에 맞는 검색 결과가 없습니다.")

sort_col1, sort_col2 = st.columns([0.68, 0.32])
sort_option = sort_col1.radio("정렬", ["종합 추천순", "타베로그순", "구글맵순"], horizontal=True, label_visibility="collapsed")
only_unvisited = sort_col2.checkbox("안 가본 곳만", value=False)

if only_unvisited:
    unvisited = filtered[filtered["visited"] == False]
    if unvisited.empty and not filtered.empty:
        st.info("조건에 맞는 곳이 모두 방문한 곳이라 제외됐어요.")
    filtered = unvisited

filtered = filtered.copy()
filtered["hybrid_score"] = filtered.apply(
    lambda r: (r["tabelog"] * 1.2 + r["google"]) if r["tabelog"] > 0 else (r["google"] * 2.1),
    axis=1,
)
if sort_option == "타베로그순":
    filtered = filtered.sort_values(by=["tabelog", "google"], ascending=False)
elif sort_option == "구글맵순":
    filtered = filtered.sort_values(by=["google", "reviews"], ascending=False)
else:
    filtered = filtered.sort_values(by="hybrid_score", ascending=False)
    st.caption("종합 추천순 = 타베로그×1.2 + 구글맵 (타베로그 미등록은 구글맵×2.1)")

st.markdown(f"##### 📋 2단계: 추천 리스트 확인 ({len(filtered)}곳)")
show_all = st.checkbox(f"전체 {len(filtered)}곳 모두 펼치기 (끄면 상위 15곳만 쾌적하게 표시)", value=False)
display_df = filtered if show_all else filtered.head(15)

for idx, row in display_df.iterrows():
    with st.container(border=True):
        top1, top2 = st.columns([0.82, 0.18])
        with top1:
            st.markdown(f"#### {row['name']}")
            st.caption(f"🏷️ `{row['category']}` · 📍 `{row['area']}` · 💴 `{row['price']}`")
        with top2:
            vis = st.checkbox("방문", value=bool(row["visited"]), key=f"v_{idx}")
            if vis != bool(row["visited"]):
                st.session_state.restaurants.at[idx, "visited"] = vis
                st.session_state.dirty = True

        m1, m2 = st.columns(2)
        t_val = float(row["tabelog"])
        if t_val > 0:
            t_badge = "🔥 3.5+ 현지인 검증" if t_val >= 3.5 else "👍 준수"
            m1.metric("🇯🇵 타베로그", f"{t_val:.2f} / 5.0", t_badge)
        else:
            m1.metric("🇯🇵 타베로그", "점수 미등록", "아래 버튼으로 확인", delta_color="off")
        g_val = float(row["google"])
        rev_cnt = int(row["reviews"])
        m2.metric("🌐 구글맵", f"{g_val:.1f} / 5.0" if g_val > 0 else "정보 없음",
                  f"리뷰 {rev_cnt:,}개" if rev_cnt > 0 else "구글 기준")
        if pd.notna(row.get("tags")) and str(row["tags"]).strip():
            st.markdown(f"**✨ 특징:** `{row['tags']}`")
        if pd.notna(row["tip"]) and str(row["tip"]).strip():
            st.info(f"💡 {row['tip']}")

        s_url, d_url, t_url = build_action_links(str(row["query"]), str(row["tabelog_query"]))
        b1, b2, b3 = st.columns(3)
        b1.link_button("🚇 가는 길 찾기", d_url, use_container_width=True)
        b2.link_button("📍 구글맵 리뷰", s_url, use_container_width=True)
        b3.link_button("🍴 타베로그 확인", t_url, use_container_width=True)

        with st.expander("✏️ 타베로그 점수 기입 / 메모 수정 / 삭제"):
            ec1, ec2 = st.columns([0.5, 0.5])
            new_t_score = ec1.number_input("타베로그 평점", 0.0, 5.0, value=float(row["tabelog"]), step=0.01, key=f"edit_t_{idx}")
            new_memo = ec2.text_input("메모 수정", value=str(row["tip"]), key=f"edit_m_{idx}")
            btn_save, btn_del = st.columns([0.7, 0.3])
            if btn_save.button("수정 반영", key=f"upd_{idx}", use_container_width=True):
                st.session_state.restaurants.at[idx, "tabelog"] = new_t_score
                st.session_state.restaurants.at[idx, "tip"] = new_memo
                st.session_state.dirty = True
                st.rerun()
            confirm_key = f"confirm_del_{idx}"
            if st.session_state.get(confirm_key):
                st.warning(f"'{row['name']}'을(를) 삭제할까요?")
                yes, no = st.columns(2)
                if yes.button("삭제 확인", key=f"yes_del_{idx}", use_container_width=True):
                    st.session_state.pop(confirm_key, None)
                    st.session_state.restaurants = st.session_state.restaurants.drop(idx).reset_index(drop=True)
                    st.session_state.dirty = True
                    st.rerun()
                if no.button("취소", key=f"no_del_{idx}", use_container_width=True):
                    st.session_state.pop(confirm_key, None)
                    st.rerun()
            elif btn_del.button("🗑️ 삭제", key=f"del_{idx}", use_container_width=True):
                st.session_state[confirm_key] = True
                st.rerun()

st.divider()
if st.button("☁️ 변경사항(새 식당/타베로그 점수/방문체크) 구글 시트에 저장", use_container_width=True):
    if save_to_sheet():
        st.cache_data.clear()
        st.toast("구글 시트에 저장 완료! 다음 접속 때도 유지됩니다.", icon="✅")
        st.rerun()
