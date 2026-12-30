import pandas as pd
import streamlit as st

st.title("My Weather Dashboard")

fact = pd.read_csv("data/gold/fact_weather.csv", parse_dates=["date"])
cities = pd.read_csv("data/gold/dim_city.csv")
data = fact.merge(cities, on="city_id")

picked = st.multiselect("Cities", cities["city"], default=list(cities["city"]))
data = data[data["city"].isin(picked)]

st.subheader("Highest temperature each day (°C)")
st.line_chart(data.pivot(index="date", columns="city", values="max_temp_c"))

st.subheader("Rain and snow each day (mm of water)")
# Dates as text, so each day gets its own group of bars, side by side
rain = data.assign(day=data["date"].dt.strftime("%Y-%m-%d"))
st.bar_chart(rain.pivot(index="day", columns="city", values="rain_mm"), stack=False)

if not data.empty:
    st.caption(f"Latest day in the data: {data['date'].max():%d %B %Y}")
st.caption("Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0)")
