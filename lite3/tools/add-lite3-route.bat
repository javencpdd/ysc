@echo off
REM ============================================================
REM  add-lite3-route.bat
REM  Run as Administrator: add a PERSISTENT static route from this
REM  PC to the Lite3 internal subnet 192.168.1.0/24, so that
REM  103 (192.168.1.103) and 120 (192.168.1.120) are reachable.
REM
REM  Gateway is auto-detected:
REM    - 192.168.2.1    when PC is on the robot hotspot
REM                     YSC-JYML-aw3bal-5G (120 p2p0)   <-- preferred
REM    - 192.168.0.197  when PC is on the Tenda WiFi
REM                     (120 wlan0)
REM
REM  120 already has ip_forward=1 and
REM  "MASQUERADE -s 192.168.2.0/24 -o eth1", so only this PC-side
REM  route is missing.
REM ============================================================
setlocal
set ROUTE_NET=192.168.1.0
set ROUTE_MASK=255.255.255.0
set GATEWAY=

echo [0/4] Detecting gateway...
ping -n 1 -w 1200 192.168.2.1 >nul 2>&1
if not errorlevel 1 set GATEWAY=192.168.2.1

if not defined GATEWAY (
    ping -n 1 -w 1200 192.168.0.197 >nul 2>&1
    if not errorlevel 1 set GATEWAY=192.168.0.197
)

if not defined GATEWAY (
    echo [!] Neither 192.168.2.1 [robot hotspot] nor 192.168.0.197 [Tenda]
    echo     is reachable.
    echo     Connect the PC to YSC-JYML-aw3bal-5G or to the Tenda WiFi first.
    goto :end
)
echo [ok] Gateway = %GATEWAY%

echo [1/4] Removing any stale route (ignore errors)...
route delete %ROUTE_NET% >nul 2>&1

echo [2/4] Adding PERSISTENT route (route -p: survives reboot)...
route -p add %ROUTE_NET% mask %ROUTE_MASK% %GATEWAY%
if errorlevel 1 (
    echo [!] FAILED: this window is probably NOT running as Administrator.
    echo     Right-click this file and choose "Run as administrator".
    goto :end
)

echo [3/4] Route table entry:
route print | findstr /C:"192.168.1.0"

echo [4/4] Quick reachability test...
ping -n 1 -w 1200 192.168.1.103 >nul 2>&1 && echo [ok] 103 reachable || echo [!] 103 not reachable yet
ping -n 1 -w 1200 192.168.1.120 >nul 2>&1 && echo [ok] 120 reachable || echo [!] 120 not reachable yet

echo.
echo DONE. Test with:  ssh ysc@192.168.1.103   ssh ysc@192.168.1.120
echo Note: 120 is also directly reachable as 192.168.2.1 on the hotspot.
:end
endlocal
pause
