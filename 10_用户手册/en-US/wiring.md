# Firmware update · First check which port is plugged in

[Software Operation](software.md) · [L1 Board](l1.md) · Update Protection Mechanism

**Online download requires only a computer. ** You can browse and cache the version even if the board is not online. Installation requires identifying the specific target board and the update channels it actually supports. Connecting two USB cables is not a prerequisite for the update. The current preview does not have a burning function. The following are user tips for subsequent implementation of the official software one by one.

## Wiring Wizard

Enter the firmware center and first display "Board type/Hardware version/UID tail number/Communication interface/Update interface/Current version → Target version". Identified by handshake roles and bootloader capabilities, not just counting COM ports. Use "unknown" for undetected interfaces and do not claim that the physical status of the cable is known.

|Detected situation|Text displayed to the user by the interface|Main buttons|
|---|---|---|
|No device| can view and download firmware. To install, please connect the target board with a data cable and confirm the board number first. |View version, connection instructions|
|The light is on on the board but not recognized by the computer|Please check the power supply, startup status, data cable and system driver. The charging cable may not have a data connection. |Recheck, driver help|
|USB1 only, USB update capability verified|USB1 connected. Just keep this line connected, no need to plug in the serial port again. |Check compatible versions|
|Only USB1, can only collect|USB1 can be connected to the readout board. This port is not open for updates in the current version. You can download it first. |Download and check how to update this board|
|USB2 only, serial port update capability verified|USB2 serial port connected. Can be updated with the current data line. Please close other programs occupying the serial port and maintain power supply. |Check compatible versions|| USB2 only, board only supports USB1 update | Currently USB2 debug serial port. Please end the collection first and save the record. After the software displays "can change the line", change the connection to USB1, and then select the board again to confirm. Downloaded packages will be retained. |End collection and retest|
|Only USB1, the board only supports serial port update|The verified update port of this board is USB2. Wait until "you can change the cable" and then connect to USB2. |Check the interface location and re-detect|
|Only CH340 or COM, no valid reply|The computer has recognized the serial port interface, but the readout board has not been confirmed yet. Please check whether the serial port and application are started and the port is occupied. |Retry Handshake, Help|
|Both ports on the same board are |merged into one device. Operations will only be done through the verified update port, and the other port will be temporarily read-only. Keep existing cables. |View targets, check compatible versions||The two lines belong to different boards or have conflicting board numbers|Multiple targets are found and the device to be updated cannot be automatically determined. Please check the board number and UID. |Return to device list|
|See generic ROM DFU or boot serial port, cannot read trusted board|Maintenance mode detected, cannot confirm hardware version. Normal updates are locked. |View this board recovery guide|
|Neither interface has verified update capabilities |The board is not yet open for online writing. Materials and verified version packages can be downloaded. |View manual, save package|

## When can the line be unplugged?

- **Only downloading over the internet** The progress bar says "Downloading to computer, not written to device yet". Allow download cancellation. Before changing the interface, you must confirm that there is no recording, acquisition, boot switching or writing, release the connection and clearly display "can change the line". Unplugging the single-line power supply will cause a restart, and the original confirmation will automatically become invalid after reconnecting.
- **Preparing to enter boot mode** After the user confirms the device, it prompts "Please keep the power supply and connection. The device may disappear briefly and is waiting for the same board to reappear." The interface continues to display the locked target. The old COM number shall not automatically continue when it is taken over by another board.
- **Erasing, Writing or Verifying** Shows the stage, progress and last response time. It says "Do not unplug, press reset or turn off the computer". Stages that are not safe to interrupt do not offer immediate cancellation. Window close requests are either waited for or aborted as safely as the device supports.- **Accidental disconnection or timeout** prompts "The update result is unknown. Please retain the existing power supply and other connections, and do not reset repeatedly. Check the status of the board first, and then follow the recovery wizard." It does not automatically switch to another port for rewriting and does not erase repeatedly. Keep diagnostic records when there is no way to tell.
- **Restart Verification** Read back the same UID, hardware revision, actual version and self-test status to confirm that the trial startup has been completed. Clearly distinguish between "upgrade successful", "restored to the old version", "awaiting confirmation" and "restore failed". It remains idle after success, allowing the user to actively re-collect.

### Special instructions for L1 / V1-mini

At this stage, we are only designing based on downloading and guidance. USB1 is native USB, USB2 is USART1 connected by CH340X. Serial port acquisition settings 115200/8N1 are only used for application communication. Common CDC, serial port, BOOT key and chip built-in ROM are not enough to prove that they can be safely updated according to the whole board version. The average user doesn't need to try key combinations, select Flash addresses, or find bare bins on their own. Maintenance operations must use procedures that have been verified on the corresponding real board.


---

**ArrayReader 1.1.0 actual interface**: The above text appears in the wiring wizard area of ​​"Firmware Center". The current version does not have a real burning entrance; L1 only views and downloads. The small characters under the device name only use one sentence to update the status without pop-up windows.