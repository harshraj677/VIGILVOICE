#!/bin/sh
# Fills the settings into the templates (in memory, never in the image) and starts Asterisk.
set -eu
for name in SIP_PASSWORD_1001 SIP_PASSWORD_1002 AMI_PASSWORD; do
  eval "value=\$$name"
  # Other characters could change the meaning of a line in a configuration file.
  case "$value" in *[!A-Za-z0-9]*) echo "$name: use letters and digits only" >&2; exit 1 ;; esac
  [ "${#value}" -ge 16 ] || { echo "$name: use 16 characters or more" >&2; exit 1; }
done
umask 077
for file in /templates/*.conf; do
  envsubst '$PBX_ADDRESS $SIP_PORT $RTP_START $RTP_END $AUDIO_BRIDGE $SIP_PASSWORD_1001 $SIP_PASSWORD_1002 $AMI_PASSWORD' \
    < "$file" > "/etc/asterisk/${file##*/}"
done
# Asterisk reports an error for each of these that is missing. Empty means its defaults.
for name in acl ccss cel features indications pjproject udptl; do
  : > "/etc/asterisk/$name.conf"
done
unset SIP_PASSWORD_1001 SIP_PASSWORD_1002 AMI_PASSWORD
exec asterisk -f
