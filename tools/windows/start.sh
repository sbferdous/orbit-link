#!/bin/bash
# the Windows 10 test PC: hidden screen, phone's port 57391 on this computer leads to Orbit Link inside it (loopback only)
cd ~/orbit-win/vm; CD=${INSTALL:+-drive file=${ISO:-../iso/win10.iso},media=cdrom,index=1 -drive file=agent.iso,media=cdrom,index=2}
exec nice -n 5 qemu-system-x86_64 -name orbit-win10 -enable-kvm -machine q35 -cpu host,hv_relaxed,hv_spinlocks=0x1fff,hv_vapic,hv_time -smp 4 -m ${MEM:-4096} \
 -drive file=${DISK:-win10.qcow2},if=ide,index=0,cache=writeback,discard=unmap $CD -vga none -device VGA,xres=1440,yres=900,vgamem_mb=32 -display none -usb -device usb-tablet \
 -audiodev none,id=a -device ich9-intel-hda -device hda-duplex,audiodev=a -device e1000,netdev=n -rtc base=localtime \
 -netdev user,id=n,hostfwd=tcp:127.0.0.1:57391-:47391,hostfwd=udp:127.0.0.1:57392-:47392,hostfwd=tcp:127.0.0.1:47399-:47393,hostfwd=tcp:127.0.0.1:47393-:47393 -qmp unix:qmp,server,nowait
