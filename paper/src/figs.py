import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import pandas as pd, numpy as np
plt.rcParams.update({'font.family':'serif','font.serif':['Times New Roman'],'font.size':8,'mathtext.fontset':'stix','axes.linewidth':0.6})
OUT='C:/Users/Asus/Desktop/ESD/report/ieee/figures/'
d=pd.read_csv('C:/Users/Asus/Desktop/ESD/logs/5_benchmark.csv')
def save(f,n): f.savefig(OUT+n,dpi=300,bbox_inches='tight',pad_inches=0.02); plt.close(f)
def box(ax,x,y,w,h,t,fc='#f2f2f2',fs=7,bold=False):
    ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle='round,pad=0.01,rounding_size=0.04',fc=fc,ec='black',lw=0.6))
    ax.text(x+w/2,y+h/2,t,ha='center',va='center',fontsize=fs,weight='bold' if bold else 'normal')
def arr(ax,a,b,t=None,ls='-',both=False,off=(0,0.05)):
    ax.add_patch(FancyArrowPatch(a,b,arrowstyle='<|-|>' if both else '-|>',mutation_scale=7,lw=0.6,ls=ls,color='black'))
    if t: ax.text((a[0]+b[0])/2+off[0],(a[1]+b[1])/2+off[1],t,ha='center',va='bottom',fontsize=6)
def canvas(w,h,xl,yl):
    f,ax=plt.subplots(figsize=(w,h)); ax.set_xlim(0,xl); ax.set_ylim(0,yl); ax.axis('off'); return f,ax

# 1 architecture
f,ax=canvas(5.0,3.4,10,7)
ax.add_patch(FancyBboxPatch((0.1,3.7),3.3,3.1,boxstyle='round,pad=0.02',fc='white',ec='black',lw=0.6,ls='--')); ax.text(1.75,6.45,'PC (Python)',ha='center',fontsize=7,weight='bold')
box(ax,0.3,5.4,2.9,0.8,'GUI app / benchmark.py'); box(ax,0.3,4.5,2.9,0.7,'gl_sender: SaW / GBN, RTO'); box(ax,0.3,3.85,2.9,0.5,'gl_faults (injection)',fc='#e0e0e0',fs=6)
box(ax,4.0,4.6,1.9,1.2,'ST-LINK\nVCP (USB)'); arr(ax,(3.4,5.2),(4.0,5.2),'USB',both=True)
ax.add_patch(FancyBboxPatch((0.1,0.1),9.8,3.2,boxstyle='round,pad=0.02',fc='white',ec='black',lw=0.6,ls='--')); ax.text(5,2.85,'STM32G0B1RE (bare metal, 16 MHz HSI)',ha='center',fontsize=7,weight='bold')
box(ax,0.3,1.2,1.6,1.1,'USART2\n115200 8N1'); box(ax,2.3,1.2,1.7,1.1,'RX ISR\nring 1024 B'); box(ax,4.4,1.2,1.7,1.1,'Frame parser\nCRC-32')
box(ax,6.5,1.7,1.5,0.8,'Seq/ARQ\nlogic',fs=6.5); box(ax,8.3,1.7,1.4,0.8,'16 KB file\nbuffer',fs=6.5); box(ax,6.5,0.35,1.5,0.8,'ACK/NACK\nTX',fs=6.5); box(ax,8.3,0.35,1.4,0.8,'TIM2 PWM\nLED',fs=6.5)
box(ax,0.3,0.3,1.6,0.6,'SysTick 1 ms',fs=6)
arr(ax,(4.95,4.6),(1.1,2.3),'UART TX/RX',both=True,off=(0.9,0)); arr(ax,(1.9,1.75),(2.3,1.75)); arr(ax,(4.0,1.75),(4.4,1.75)); arr(ax,(6.1,1.9),(6.5,2.1)); arr(ax,(8.0,2.1),(8.3,2.1)); arr(ax,(7.25,1.7),(7.25,1.15)); arr(ax,(8.0,0.75),(8.3,0.75)); arr(ax,(6.5,0.75),(1.9,1.4),ls=':')
save(f,'fig1_architecture.png')

def seq(name,events,h):
    f,ax=canvas(3.3,h,10,len(events)+1.5)
    top=len(events)+0.8
    for x,l in ((2,'PC sender'),(8,'STM32 receiver')):
        ax.text(x,top+0.2,l,ha='center',fontsize=7,weight='bold'); ax.plot([x,x],[0.2,top],color='black',lw=0.6)
    for i,(dirn,lab,lost) in enumerate(events):
        y=top-0.6-i*1.0
        if dirn=='note': ax.text(5,y-0.25,lab,ha='center',fontsize=6,style='italic'); continue
        a,b=((2,y),(8,y-0.5)) if dirn=='>' else ((8,y),(2,y-0.5))
        if lost:
            mid=(a[0]+0.55*(b[0]-a[0]),a[1]+0.55*(b[1]-a[1]))
            ax.plot([a[0],mid[0]],[a[1],mid[1]],color='black',lw=0.6,ls='--'); ax.text(mid[0],mid[1],'X',ha='center',va='center',fontsize=9,weight='bold')
            ax.text((a[0]+mid[0])/2,(a[1]+mid[1])/2+0.08,lab+' (lost)',ha='center',va='bottom',fontsize=6)
        else: arr(ax,a,b,lab,off=(0,0.02))
    save(f,name)
seq('fig2_saw.png',[('>','DATA seq 0',0),('<','ACK 0',0),('>','DATA seq 1',1),('note','timeout (fixed RTO 0.3 s)',0),('>','DATA seq 1 (retransmission)',0),('<','ACK 1',0),('>','DATA seq 2',0),('<','ACK 2',0)],2.4)
seq('fig3_gbn.png',[('>','DATA 0',0),('>','DATA 1',1),('>','DATA 2',0),('>','DATA 3',0),('<','ACK 0',0),('note','DATA 2, 3: 0 < d < W, dropped silently',0),('note','timer of base (seq 1) expires',0),('>','DATA 1 (go back)',0),('>','DATA 2',0),('>','DATA 3',0),('<','ACK 1, 2, 3 (cumulative at sender)',0)],2.9)

def flow(name,steps,w=4.6):
    n=len(steps); f,ax=canvas(w,0.36*n+0.2,10,n*1.0+0.2)
    for i,(t,kind) in enumerate(steps):
        y=n-1-i+0.2
        box(ax,0.6,y+0.12,8.8,0.7,t,fc='#e0e0e0' if kind=='d' else '#f7f7f7',fs=6.3)
        if i<n-1: arr(ax,(5,y+0.12),(5,y-0.18))
    save(f,name)
flow('fig4_rto.png',[('Write frame; start timer of base frame with current RTO','p'),('ACK before deadline?  (yes: next box; no: timeout branch)','d'),('Frame written exactly once? (Karn: else no sample)','d'),('First sample: SRTT = R, RTTVAR = R/2','p'),('Else: RTTVAR = 0.75 RTTVAR + 0.25|SRTT - R|;  SRTT = 0.875 SRTT + 0.125 R','p'),('RTO = min(2.0 s, max(0.1 s, SRTT + 4 RTTVAR))','p'),('Timeout branch: RTO = min(2 RTO, 2.0 s); resend from base','d'),('6 failed attempts on the same base: SendFailed','p')])

f,ax=canvas(4.6,2.9,10,7.4)
L=[('crc = 0xFFFFFFFF','p'),('crc ^= next byte','p'),('repeat 8 times:\nif LSB: crc = (crc>>1) ^ 0xEDB88320\nelse: crc = crc>>1','d'),('more bytes? loop','p'),('return crc ^ 0xFFFFFFFF','p')]
R=[('crc = 0xFFFFFFFF','p'),('i = (crc ^ byte) & 0xFF','p'),('crc = T[i] ^ (crc >> 8)\n(T: 256 x 32 bit in flash)','d'),('more bytes? loop','p'),('return crc ^ 0xFFFFFFFF','p')]
for x0,steps,t in ((0.1,L,'(a) Bitwise: 8 steps per byte'),(5.2,R,'(b) Table: 1 lookup per byte')):
    ax.text(x0+2.35,7.05,t,ha='center',fontsize=7,weight='bold')
    hs=[0.6,0.6,1.3,0.6,0.6]; y=6.8
    for i,((s,k),hh) in enumerate(zip(steps,hs)):
        y-=hh+0.35; box(ax,x0,y,4.7,hh,s,fc='#e0e0e0' if k=='d' else '#f7f7f7',fs=6.2)
        if i<4: arr(ax,(x0+2.35,y),(x0+2.35,y-0.35))
save(f,'fig5_crc.png')

f,ax=canvas(5.0,2.6,10,5.6)
box(ax,0.2,3.9,2.6,1.2,'Sender\n(send_data /\nsend_window)'); box(ax,3.4,3.9,3.1,1.2,'FaultyLink hooks\n_write / _accept_ack\n(attempt 0 only)',fc='#e0e0e0')
box(ax,7.2,3.9,2.6,1.2,'Serial port\n(ST-LINK VCP)')
arr(ax,(2.8,4.5),(3.4,4.5)); arr(ax,(6.5,4.5),(7.2,4.5))
fl=['corruption @3: byte flipped after CRC','loss @7: frame not written','duplicate @10: frame written twice','ack_loss @12: first ACK ignored','interruption @15: port closed 1.5 s']
for i,t in enumerate(fl): ax.text(2.9,3.35-i*0.5,'- '+t,fontsize=6)
box(ax,7.6,0.4,2.2,2.7,'STM32:\nbad CRC ->\nNACK 1;\nduplicate ->\nre-ACK;\ngap -> drop\nor NACK 6',fs=5.8)
arr(ax,(8.7,3.9),(8.7,3.1),both=True)
ax.text(0.0,0.5,'Recovery: timeout or NACK 1\n-> retransmit / go back;\nend: SHA-256 of readback',fontsize=6)
save(f,'fig6_faults.png')

flow('fig7_bench.png',[('Loop: mode x condition x size (1000, 4000, 16384 B) x rep 1..5','p'),('RESET (payload byte = W), FILE_START(size)','p'),('Timed DATA phase: first DATA write -> ACK of last chunk','d'),('STATS_REQ: board counters (CRC, dup, seq, drops, overruns)','p'),('READ_REQ readback -> SHA-256 compared with source file','p'),('Append CSV row (270 rows) and summary log','p')])

conds=['clean','corruption','loss','duplicate','ack_loss','interruption','all5']
f,axs=plt.subplots(3,1,figsize=(3.4,4.0),sharex=True)
for ax,s in zip(axs,[1000,4000,16384]):
    x=np.arange(len(conds))
    for k,(m,lab,c) in enumerate((('saw','Baseline (SaW, fixed RTO)','#c8c8c8'),('gbn8a','Optimized (GBN W=8, adaptive RTO)','#404040'))):
        g=d[(d['mode']==m)&(d['size']==s)].groupby('condition')['throughput_Bps']
        mu=[g.mean()[c_] for c_ in conds]; sd=[g.std()[c_] for c_ in conds]
        ax.bar(x+(k-0.5)*0.38,mu,0.38,yerr=sd,color=c,edgecolor='black',lw=0.4,label=lab,error_kw={'lw':0.5,'capsize':1})
    ax.axhline(9701,ls='--',lw=0.6,color='black'); ax.set_ylabel('Throughput (B/s)',fontsize=6.5); ax.set_title('%d B file'%s,fontsize=7,pad=2); ax.set_ylim(0,11500); ax.tick_params(labelsize=6.5)
axs[0].legend(fontsize=6,loc='lower center',frameon=False,ncol=2,bbox_to_anchor=(0.5,1.12))
for ax in axs: ax.text(6.6,9750,'limit 9701 B/s',fontsize=5.5,ha='right',va='bottom')
axs[-1].set_xticks(np.arange(len(conds))); axs[-1].set_xticklabels(['clean','corrupt','loss','duplicate','ACK loss','interrupt','all five'],fontsize=6.3)
f.tight_layout(h_pad=0.4); save(f,'fig8_throughput.png')

f,axs=plt.subplots(1,2,figsize=(3.4,1.65))
ws=[('saw',1),('gbn2',2),('gbn4',4),('gbn8a',8)]
for ax,cond in zip(axs,['clean','all5']):
    for s,mk in ((1000,'o'),(4000,'s'),(16384,'^')):
        y=[d[(d['mode']==m)&(d['size']==s)&(d['condition']==cond)]['throughput_Bps'].mean() for m,_ in ws]
        ax.plot([1,2,4,8],y,marker=mk,ms=3,lw=0.7,color='black',label='%d B'%s)
    ax.set_xscale('log',base=2); ax.set_xticks([1,2,4,8]); ax.set_xticklabels(['1','2','4','8']); ax.set_xlabel('Window size W',fontsize=7); ax.set_title('clean link' if cond=='clean' else 'all five faults',fontsize=7,pad=2); ax.tick_params(labelsize=6.5)
axs[0].set_ylabel('Throughput (B/s)',fontsize=6.5); axs[1].legend(fontsize=5.5,frameon=False)
f.tight_layout(w_pad=0.6); save(f,'fig9_window.png')
print('ok')
