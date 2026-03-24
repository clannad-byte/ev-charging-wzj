# -*- coding: utf-8 -*-
import streamlit as st
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import sys, os
sys.path.append(os.path.join(os.path.dirname(__file__), "src"))
from src.data_fetcher import fetch_data
from src.price_model import train_price_model
from src.optimizer import optimize_charging
from src.blockchain import record_charging,get_carbon_account,get_user_history,get_network_stats,estimate_peak_shifted
import matplotlib
from matplotlib import font_manager as _fm
def _setup_chinese_font():
    for font in ['Microsoft YaHei','SimHei','SimSun']:
        if font in {f.name for f in _fm.fontManager.ttflist}:
            matplotlib.rcParams['font.family']=font; matplotlib.rcParams['axes.unicode_minus']=False; return
    for p in [r'C:\Windows\Fonts\msyh.ttc',r'C:\Windows\Fonts\simhei.ttf']:
        if os.path.exists(p):
            _fm.fontManager.addfont(p); prop=_fm.FontProperties(fname=p)
            matplotlib.rcParams['font.family']=prop.get_name(); matplotlib.rcParams['axes.unicode_minus']=False; return
_setup_chinese_font()
st.set_page_config(page_title="电动车智能充电助手",page_icon="⚡",layout="wide")
st.markdown("""<style>.tip-box{background:#e8f5e9;border-left:4px solid #4caf50;padding:10px 14px;border-radius:6px;margin:6px 0;}.warn-box{background:#fff3e0;border-left:4px solid #ff9800;padding:10px 14px;border-radius:6px;margin:6px 0;}.info-box{background:#e3f2fd;border-left:4px solid #2196f3;padding:10px 14px;border-radius:6px;margin:6px 0;}.step-box{background:#f3e5f5;border-left:4px solid #9c27b0;padding:10px 14px;border-radius:6px;margin:6px 0;}.chain-box{background:#e8eaf6;border-left:4px solid #3f51b5;padding:10px 14px;border-radius:6px;margin:6px 0;}</style>""",unsafe_allow_html=True)
def _cls(p,lo,hi): return 'peak' if p>=hi else ('valley' if p<=lo else 'mid')
def plot_price_heatmap(p24):
    lo=np.percentile(p24,33); hi=np.percentile(p24,67)
    colors=['#e74c3c' if _cls(p,lo,hi)=='peak' else ('#2ecc71' if _cls(p,lo,hi)=='valley' else '#f39c12') for p in p24]
    fig,ax=plt.subplots(figsize=(12,3))
    bars=ax.bar(range(24),p24,color=colors,edgecolor='white',linewidth=0.5)
    ax.set_xlabel('小时'); ax.set_ylabel('电价(元/kWh)'); ax.set_title('今日24小时分时电价',fontsize=13,fontweight='bold')
    ax.set_xticks(range(24)); ax.set_xticklabels([f'{h}时' for h in range(24)],rotation=45,fontsize=8); ax.set_ylim(0,max(p24)*1.25)
    for bar,price in zip(bars,p24): ax.text(bar.get_x()+bar.get_width()/2,bar.get_height()+0.005,f'{price:.3f}',ha='center',va='bottom',fontsize=6.5,rotation=90)
    ax.legend(handles=[mpatches.Patch(color='#e74c3c',label=f'峰时(>={hi:.3f})'),mpatches.Patch(color='#f39c12',label='平时'),mpatches.Patch(color='#2ecc71',label=f'谷时(<={lo:.3f})')],loc='upper right',fontsize=9)
    ax.grid(axis='y',alpha=0.3); plt.tight_layout(); return fig,lo,hi
def plot_ai_forecast(hist,pred):
    fig,ax=plt.subplots(figsize=(12,4))
    ax.plot(range(len(hist)),hist,color='#3498db',lw=1.5,label='历史电价')
    ax.plot(range(len(hist),len(hist)+len(pred)),pred,color='#e74c3c',lw=2,ls='--',marker='o',ms=3,label='AI预测')
    ax.axvline(len(hist)-1,color='#95a5a6',ls=':',lw=1.5); ax.set_xlabel('时间步'); ax.set_ylabel('电价(元/kWh)'); ax.set_title('AI预测明日电价走势',fontsize=13,fontweight='bold')
    ax.legend(); ax.grid(True,alpha=0.3); plt.tight_layout(); return fig
def plot_smart_charging(plan_df,p24):
    fig,(ax1,ax2)=plt.subplots(2,1,figsize=(12,7))
    hours=plan_df['hour'].values; charge=plan_df['charge_power_kw'].values; soc=plan_df['battery_soc_percent'].values
    lo=np.percentile(p24,33); hi=np.percentile(p24,67)
    bc=['#2ecc71' if _cls(p24[max(0,min(int(h)-1,len(p24)-1))],lo,hi)=='valley' else ('#e74c3c' if _cls(p24[max(0,min(int(h)-1,len(p24)-1))],lo,hi)=='peak' else '#f39c12') for h in hours[1:]]
    ax1.bar(hours[1:],charge[1:],color=bc,alpha=0.8,label='充电功率(kW)'); ax1b=ax1.twinx()
    ax1b.plot(range(1,len(p24)+1),p24,color='#8e44ad',lw=2,marker='o',ms=3,label='电价')
    ax1.set_ylabel('充电功率(kW)'); ax1b.set_ylabel('电价(元/kWh)'); ax1.set_title('智能充电功率 vs 分时电价',fontsize=12,fontweight='bold')
    l1,lb1=ax1.get_legend_handles_labels(); l2,lb2=ax1b.get_legend_handles_labels(); ax1.legend(l1+l2,lb1+lb2,loc='upper right',fontsize=9); ax1.grid(axis='y',alpha=0.3)
    ax2.plot(hours,soc,color='#27ae60',lw=2.5,marker='o',ms=4); ax2.fill_between(hours,soc,alpha=0.15,color='#27ae60')
    ax2.axhline(soc[0],color='#3498db',ls='--',lw=1.5,label=f'初始{soc[0]:.1f}%'); ax2.axhline(soc[-1],color='#e74c3c',ls='--',lw=1.5,label=f'最终{soc[-1]:.1f}%')
    ax2.set_xlabel('小时'); ax2.set_ylabel('电量(%)'); ax2.set_title('电池电量变化曲线',fontsize=12,fontweight='bold'); ax2.set_ylim(0,105); ax2.legend(); ax2.grid(True,alpha=0.3)
    plt.tight_layout(); return fig
def generate_advice(p24,plan_df,lo,hi,saving,saving_pct):
    adv=[]
    vh=[h for h in range(24) if _cls(p24[h],lo,hi)=='valley']; ph=[h for h in range(24) if _cls(p24[h],lo,hi)=='peak']
    if vh: adv.append(("tip",f"最佳充电时段：{vh[0]}时～{vh[-1]+1}时（谷时电价{min(p24):.4f}元/kWh）"))
    if ph: adv.append(("warn",f"高峰{ph[0]}时～{ph[-1]+1}时电价最贵（{max(p24):.4f}元/kWh），请避免此时充电"))
    if saving>0: adv.append(("tip",f"本次智能充电预计节省¥{saving:.2f}（{saving_pct:.1f}%）"))
    spread=max(p24)-min(p24)
    adv.append(("tip" if spread>0.3 else "info",f"今日峰谷价差{spread:.3f}元/kWh，{'强烈建议使用智能充电' if spread>0.3 else '优化效果有限但长期坚持仍有节省'}"))
    return adv
def main():
    st.title("⚡ 电动车智能充电助手")
    st.markdown("---")
    st.sidebar.header("⚙️ 参数设置")
    days=st.sidebar.slider("历史数据天数",1,14,7)
    presets={"自定义":None,"比亚迪汉EV5(60kWh)":(60.0,7.0),"比亚迪唐(82kWh)":(82.0,7.0),"特斯拉Model3":(60.0,11.0),"小鹏(41kWh)":(41.0,6.6)}
    pc=st.sidebar.selectbox("快速选车型",list(presets.keys()))
    _cap,_rate=presets[pc] if presets[pc] else (60.0,7.0)
    battery_capacity=st.sidebar.number_input("电池容量(kWh)",10.0,150.0,_cap,1.0)
    max_charge_rate=st.sidebar.number_input("充电桩功率(kW)",3.0,22.0,_rate,0.5)
    initial_soc=st.sidebar.slider("当前电量(%)",0,100,70)/100
    target_soc=st.sidebar.slider("目标电量(%)",0,100,90)/100
    epochs=st.sidebar.slider("AI训练轮数",10,100,50,10)
    col1,col2,col3=st.columns(3)
    with col1:
        if st.button("📥 获取数据",use_container_width=True):
            with st.spinner("获取数据..."):
                try:
                    pdf,ddf=fetch_data(days=days)
                    st.session_state.prices_df=pdf; st.session_state.demands_df=ddf
                    st.session_state.prices_24=pdf["price"].values[:24]
                    st.success(f"✅ 成功{len(pdf)}条")
                except Exception as e: st.error(f"❌ {e}")
    with col2:
        if st.button("🤖 AI预测",use_container_width=True):
            if "prices_df" not in st.session_state: st.warning("请先获取数据")
            else:
                with st.spinner("AI预测中..."):
                    try:
                        pred=train_price_model(st.session_state.prices_df,epochs=epochs)
                        rec=st.session_state.prices_df["price"].values[-24:]
                        predicted=pred.predict_multiple_steps(rec,steps=24)
                        st.session_state.predictor=pred; st.session_state.predicted_prices=predicted
                        st.success(f"✅ 均价:{predicted.mean():.3f}元")
                    except Exception as e: st.error(f"❌ {e}")
    with col3:
        if st.button("⚡ 生成充电计划",use_container_width=True,type="primary"):
            if "prices_df" not in st.session_state: st.warning("请先获取数据")
            else:
                with st.spinner("优化中..."):
                    try:
                        p24=st.session_state.prices_df["price"].values[:24]
                        d24=st.session_state.demands_df["demand"].values[:24]
                        res,opt=optimize_charging(p24,d24,battery_capacity=battery_capacity,max_charge_rate=max_charge_rate,initial_soc=initial_soc,target_soc=target_soc)
                        st.session_state.results=res; st.session_state.optimizer=opt; st.session_state.prices_24=p24
                        st.success("✅ 充电计划已生成！")
                    except Exception as e: st.error(f"❌ {e}")
    st.markdown("---")
    # TABS_START
    if "prices_df" in st.session_state:
        tab1,tab2,tab3,tab4,tab5=st.tabs(["📊 今日电价","⚡ 充电计划","🔋 电量变化","📋 节能建议","⛓️ 区块链碳积分"])
        with tab1:
            p24=st.session_state.prices_df["price"].values[:24]
            fig,lo,hi=plot_price_heatmap(p24); st.session_state["lo"]=lo; st.session_state["hi"]=hi; st.pyplot(fig)
            st.markdown("<div class='info-box'>🔴峰时(8-11/18-21时)约0.90元 | 🟡平时约0.57元 | 🟢谷时(0-7时)约0.34元</div>",unsafe_allow_html=True)
            c1,c2,c3,c4=st.columns(4); p=st.session_state.prices_df["price"]
            with c1: st.metric("平均电价",f"¥{p.mean():.3f}")
            with c2: st.metric("高峰电价",f"¥{p.max():.3f}")
            with c3: st.metric("低谷电价",f"¥{p.min():.3f}")
            with c4: st.metric("峰谷价差",f"¥{(p.max()-p.min()):.3f}")
            if "predicted_prices" in st.session_state:
                st.markdown("---"); st.pyplot(plot_ai_forecast(st.session_state.prices_df["price"].values,st.session_state.predicted_prices))
        with tab2:
            if "optimizer" in st.session_state:
                plan_df=st.session_state.optimizer.get_charging_plan()
                p24=st.session_state.prices_24; lo=st.session_state.get("lo",np.percentile(p24,33)); hi=st.session_state.get("hi",np.percentile(p24,67))
                st.pyplot(plot_smart_charging(plan_df,p24)); st.session_state["plan_df"]=plan_df
                need_kwh=max(0.0,(target_soc-initial_soc)*battery_capacity)
                if need_kwh<=0.1:
                    st.info("✅ 当前电量已达到目标！"); cost_opt=cost_naive=saving=saving_pct=0.0
                else:
                    idx_s=np.argsort(p24); rem=need_kwh; cost_opt=0.0
                    for i in idx_s:
                        sk=min(rem,max_charge_rate); cost_opt+=sk*p24[i]; rem-=sk
                        if rem<=0: break
                    cost_naive=need_kwh*float(np.mean(p24)); saving=cost_naive-cost_opt
                    saving_pct=saving/cost_naive*100 if cost_naive>0 else 0
                    fh=max(1,int(np.ceil(need_kwh/max_charge_rate)))
                    st.session_state.update({"full_hours":fh,"cost_to_full":cost_opt,"need_kwh":need_kwh})
                st.session_state["saving"]=saving; st.session_state["saving_pct"]=saving_pct
                c1,c2,c3,c4=st.columns(4)
                with c1: st.metric("智能费用",f"¥{cost_opt:.2f}")
                with c2: st.metric("普通费用",f"¥{cost_naive:.2f}")
                with c3: st.metric("节省",f"¥{saving:.2f}",delta=f"-¥{saving:.2f}")
                with c4: st.metric("节省比例",f"{saving_pct:.1f}%")
                if need_kwh>0.1 and "full_hours" in st.session_state:
                    fh=st.session_state["full_hours"]; nk=need_kwh; cf=st.session_state["cost_to_full"]
                    st.markdown(f"<div class='tip-box'>⏱️ 预计充满：约{fh}小时（需充入{nk:.1f}kWh）| 费用：¥{cf:.2f}</div>",unsafe_allow_html=True)
                ps=plan_df.copy(); tags=[]; pvs=[]; ops=[]
                for i in range(len(ps)):
                    h=int(ps["hour"].iloc[i]); pw=ps["charge_power_kw"].iloc[i]
                    pv=p24[h-1] if 1<=h<=24 else p24[0]; c=_cls(pv,lo,hi)
                    pvs.append(round(pv,4)); tags.append("🔴峰" if c=="peak" else ("🟢谷" if c=="valley" else "🟡平"))
                    ops.append("✅" if pw>0.1 else "⏸️")
                ps["电价"]=pvs; ps["时段"]=tags; ps["状态"]=ops
                ps.columns=["小时","充电功率(kW)","电量(kWh)","电量(%)","电价","时段","状态"]
                st.dataframe(ps,use_container_width=True)
            else: st.info("👆 请先生成充电计划")
        with tab3:
            if "optimizer" in st.session_state:
                plan_df=st.session_state.get("plan_df",st.session_state.optimizer.get_charging_plan())
                fig3,ax3=plt.subplots(figsize=(12,4)); soc_col=plan_df["battery_soc_percent"]
                ax3.plot(plan_df["hour"],soc_col,color="#27ae60",lw=2.5,marker="o",ms=4)
                ax3.fill_between(plan_df["hour"],soc_col,alpha=0.15,color="#27ae60")
                ax3.axhline(soc_col.iloc[0],color="#3498db",ls="--",lw=1.5,label=f'初始{soc_col.iloc[0]:.1f}%')
                ax3.axhline(soc_col.iloc[-1],color="#e74c3c",ls="--",lw=1.5,label=f'最终{soc_col.iloc[-1]:.1f}%')
                ax3.set_xlabel("小时"); ax3.set_ylabel("电量(%)"); ax3.set_ylim(0,105); ax3.legend(); ax3.grid(True,alpha=0.3); plt.tight_layout(); st.pyplot(fig3)
            else: st.info("👆 请先生成充电计划")
        with tab4:
            if "optimizer" in st.session_state:
                plan_df=st.session_state.get("plan_df",st.session_state.optimizer.get_charging_plan())
                p24=st.session_state.prices_24; lo=st.session_state.get("lo",np.percentile(p24,33)); hi=st.session_state.get("hi",np.percentile(p24,67))
                for kind,text in generate_advice(p24,plan_df,lo,hi,st.session_state.get("saving",0),st.session_state.get("saving_pct",0)):
                    cls={"tip":"tip-box","warn":"warn-box","info":"info-box"}.get(kind,"info-box")
                    icon={"tip":"✅","warn":"⚠️","info":"ℹ️"}.get(kind,"ℹ️")
                    st.markdown(f"<div class='{cls}'>{icon} {text}</div>",unsafe_allow_html=True)
            else: st.info("👆 请先完成数据获取和充电计划生成")
        # TAB5_START
        with tab5:
            st.subheader("⛓️ 区块链碳积分账本")
            st.markdown("<div class='chain-box'>🔗 基于<strong>Hyperledger Fabric</strong>的可信充电记录与碳减排凭证</div>",unsafe_allow_html=True)
            user_id=st.text_input("您的车辆ID",value="EV_USER_001")
            if "optimizer" in st.session_state and "saving" in st.session_state:
                need_kwh=st.session_state.get("need_kwh",0.0)
                plan_df_b=st.session_state.get("plan_df",None)
                p24_b=st.session_state.get("prices_24",[])
                saving_b=st.session_state.get("saving",0.0)
                if st.button("📝 将本次充电记录上链",type="primary"):
                    ca=plan_df_b["charge_power_kw"].values[1:] if plan_df_b is not None else []
                    ps=estimate_peak_shifted(list(ca),list(p24_b)) if len(ca)>0 else 0.0
                    avgp=float(np.mean(p24_b)) if len(p24_b)>0 else 0.6
                    rec=record_charging(user_id=user_id,initial_soc=initial_soc,target_soc=target_soc,
                        battery_capacity=battery_capacity,need_kwh=need_kwh,
                        smart_cost=max(0.0,need_kwh*avgp-saving_b),naive_cost=need_kwh*avgp,peak_shifted_kwh=ps)
                    st.success(f"✅ 上链成功！TX:`{rec['tx_id']}` | 碳积分:{rec['carbon_credits']}分 | 减排:{rec['carbon_reduced_kg']:.4f}kg")
            else: st.info("👆 请先生成充电计划，再将记录上链")
            st.markdown("---"); st.subheader("🏅 我的碳积分账户")
            account=get_carbon_account(user_id)
            ca1,ca2,ca3,ca4=st.columns(4)
            with ca1: st.metric("累计碳积分",f"{account['total_credits']:.0f}分")
            with ca2: st.metric("累计节省",f"¥{account['total_saving']:.2f}")
            with ca3: st.metric("累计减排",f"{account['total_carbon_kg']:.3f}kg")
            with ca4: st.metric("充电次数",f"{account['charge_count']}次")
            st.markdown("---"); st.subheader("📜 链上充电历史")
            history=get_user_history(user_id)
            if history:
                hdf=pd.DataFrame(history)[["timestamp","need_kwh","smart_cost","saving","carbon_reduced_kg","carbon_credits","tx_id"]]
                hdf.columns=["时间","充电量(kWh)","智能费用(元)","节省(元)","减排(kg)","碳积分","TX ID"]
                st.dataframe(hdf,use_container_width=True)
            else: st.info("暂无链上记录")
            st.markdown("---"); st.subheader("🌍 全网节能统计")
            stats=get_network_stats()
            ns1,ns2,ns3,ns4=st.columns(4)
            with ns1: st.metric("参与用户",f"{stats['total_users']}人")
            with ns2: st.metric("总减排",f"{stats['total_carbon_kg']:.2f}kg")
            with ns3: st.metric("等效植树",f"{stats['co2_trees_equivalent']}棵")
            with ns4: st.metric("全网节省",f"¥{stats['total_saving_yuan']:.2f}")
            st.caption("🟢 Fabric链上模式" if stats['on_chain'] else "🟡 Mock本地模式（Fabric网络未连接）")
    st.markdown("---")
    st.markdown("<div style='text-align:center;color:#7f8c8d'>⚡ 电动车智能充电助手 | 节能减排 | Streamlit + TensorFlow + Pyomo + Hyperledger Fabric</div>",unsafe_allow_html=True)

if __name__ == "__main__":
    main()
