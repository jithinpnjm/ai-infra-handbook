import os,subprocess
A=os.path.abspath('art')
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
def pin(n,x,y,c='#d9730d'):
    return f'<div class="pin" style="left:{x}%;top:{y}%;background:{c}">{n}</div>'
def card(n,t,d,c):
    return f'<div class="card"><div class="num" style="background:{c}">{n}</div><div><b>{t}</b><span>{d}</span></div></div>'
html=f'''<!doctype html><meta charset=utf-8><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{width:2200px;height:2110px;background:#f4f1ea;font-family:-apple-system,'Helvetica Neue',Arial,sans-serif;color:#10213d;overflow:hidden}}
.hd{{margin:34px 50px 0;display:flex;align-items:flex-end;justify-content:space-between}}
.hd h1{{font-size:76px;letter-spacing:-1px}} .hd h1 em{{font-style:normal;color:#d9730d}}
.hd p{{font-size:30px;max-width:760px;color:#46587a;text-align:right;line-height:1.3}}
.sub{{margin:10px 50px 0;font-size:34px;color:#46587a}}
.sec{{margin:30px 50px 0;display:flex;gap:44px;align-items:center}}
.art{{position:relative;width:1180px;flex:none;border-radius:26px;overflow:hidden;box-shadow:0 14px 34px rgba(18,40,76,.28)}}
.art img{{display:block;width:100%}}
.pin{{position:absolute;width:62px;height:62px;border-radius:50%;color:#fff;font-weight:800;font-size:36px;display:flex;align-items:center;justify-content:center;border:5px solid #fff;box-shadow:0 4px 12px rgba(0,0,0,.35);transform:translate(-50%,-50%)}}
.cards{{display:flex;flex-direction:column;gap:20px;flex:1}}
.card{{display:flex;gap:22px;align-items:center;background:#fff;border-radius:22px;padding:20px 26px;box-shadow:0 5px 16px rgba(18,40,76,.12)}}
.num{{flex:none;width:66px;height:66px;border-radius:50%;color:#fff;font-weight:800;font-size:38px;display:flex;align-items:center;justify-content:center}}
.card b{{display:block;font-size:38px;margin-bottom:4px}} .card span{{font-size:30px;color:#46587a;line-height:1.25}}
.say{{margin:26px 50px 0;background:#12284c;color:#fff;border-radius:24px;padding:20px 34px;font-size:36px;line-height:1.3}}
.say b{{color:#ffc46b}}
.cap{{position:absolute;left:0;right:0;bottom:0;background:linear-gradient(transparent,rgba(10,22,44,.88));color:#fff;font-size:30px;padding:60px 28px 18px}}
.mbr{{display:flex;gap:44px;margin:30px 50px 0;align-items:stretch}}
.mbr .art{{width:1000px}}
.side{{flex:1;display:flex;flex-direction:column;gap:20px}}
.bar{{display:flex;border-radius:18px;overflow:hidden;height:150px;font-size:30px;font-weight:700;box-shadow:0 5px 16px rgba(18,40,76,.15)}}
.bar div{{display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center}}
.bar small{{font-weight:500;font-size:24px}}
.pts{{background:#fff;border-radius:22px;padding:22px 30px;font-size:31px;line-height:1.35;box-shadow:0 5px 16px rgba(18,40,76,.12)}}
.pts p+p{{margin-top:12px}} code{{font-family:Menlo,monospace;background:#eef3fb;padding:1px 8px;border-radius:6px}}
.h2{{margin:36px 50px 0;font-size:46px;font-weight:800}}
.h2 i{{font-style:normal;color:#d9730d;margin-right:12px}}
.take{{margin:30px 50px 0;background:#fff1d6;border:4px solid #f0a02e;border-radius:24px;padding:22px 34px;font-size:38px;font-weight:700;line-height:1.3}}
</style>
<div class=hd><h1>Before Linux: <em>Firmware</em> Wakes Up</h1><p><b>Goal:</b> see what firmware does before Linux exists, and how a legacy BIOS machine finds GRUB.</p></div>
<div class=h2><i>1</i>The power button starts a chain, and Linux is not in it yet</div>
<div class=sec>
 <div class=art><img src="{A}/firmware_board.jpg">
  {pin(1,13.4,76)}{pin(2,47,50)}{pin(3,28.7,39,'#1f6fd1')}{pin(4,53,70,'#1f6fd1')}{pin(5,88.7,46,'#2b8a3e')}
  <div class=cap>Orange line: the path control takes, from power button to the disk.</div></div>
 <div class=cards>
  {card(1,'Power-on','You press the power button.','#d9730d')}
  {card(2,'Firmware runs','The CPU starts the BIOS or UEFI code stored in flash.','#d9730d')}
  {card(3,'POST','Power-On Self-Test checks the CPU, memory and hardware.','#1f6fd1')}
  {card(4,'Option ROMs (optional)','Devices like RAID or network cards may run their own firmware.','#1f6fd1')}
  {card(5,'Hand-off','Firmware reads the boot order and starts boot code from the chosen disk.','#2b8a3e')}
 </div>
</div>
<div class=say><b>Important:</b> the Linux kernel has not started. Firmware only prepares hardware and hands control to a boot loader.</div>
<div class=h2><i>2</i>Legacy BIOS: the first 512 bytes of the disk decide everything</div>
<div class=mbr>
 <div class=art><img src="{A}/firmware_mbr.jpg"><div class=cap>The magnifier shows the first sector of the disk, the MBR.</div></div>
 <div class=side>
  <div class=bar><div style="flex:446;background:#cfe0fb">446 B<small>boot code</small></div><div style="flex:130;background:#ffe3b5">64 B<small>partition table</small></div><div style="flex:40;background:#f9c7d4">2 B<small>0x55AA</small></div></div>
  <div class=pts><p><b>BIOS reads the MBR</b>, which is 512 bytes, and runs its tiny boot code (stage 1).</p>
  <p>That code is too small to load a kernel, so it loads <code>core.img</code> from the post-MBR gap (traditionally 1 MiB).</p>
  <p><code>core.img</code> is GRUB: it understands filesystems, then loads the kernel and initramfs.</p>
  <p><b>BIOS + GPT disk:</b> the gap is used by GPT, so GRUB needs a small BIOS boot partition (1 to 4 MiB, not mounted).</p></div>
 </div>
</div>
<div class=take>Key takeaway: firmware runs first and only hands control to a boot loader. On BIOS, a tiny MBR stage loads <code>core.img</code>, which loads GRUB.</div>
</html>'''
open('/tmp/ig_hybrid_2a.html','w').write(html)
out=os.path.abspath('out/linux-boot-2a-HYBRID.png')
subprocess.run([CHROME,'--headless=new','--disable-gpu','--hide-scrollbars','--force-device-scale-factor=1',f'--screenshot={out}','--window-size=2200,2110','file:///tmp/ig_hybrid_2a.html'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
print(out)
