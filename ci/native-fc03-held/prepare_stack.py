#!/usr/bin/env python3
"""Isolate the official, pinned v1.4.10 Compose stack; no credentials from outside this job."""
import os, pathlib, re, secrets, sys
root=pathlib.Path(sys.argv[1]).resolve()
project=os.environ['TP819_PROJECT']
assert re.fullmatch(r'tp819-ci-[0-9]+-[0-9]+', project)
assert not (root/'.env').exists()
registry='registry.cn-hangzhou.aliyuncs.com/thingspanel/'
# Multi-platform index digests from the official v1.4.10 release image set, not Mac image IDs.
pins={
 'thingspanel-go:v1.4.9':'eb1409e8804845420f634a74c314ffc6debd580e52c19d4e6ce8cb8d8e7b0281',
 'thingspanel-encore:v1.4.9':'b3aee8860fbbd9d1141ae1ddd9af16b572abc2176f102af0f09250e057f9586c',
 'thingspanel-mosquitto:v1.4.9':'6524a7dd80b3885f95b8f16e5879303b38dc7485a97876f97453b760cf47cecd',
 'thingspanel-vue:v1.4.10':'4ec8ec0b245727ffcae6dbb29b2aeb8a38a9415b935fec6d07ddb3883f2f99b2',
 'timescaledb:14':'6066d80f3dd1c74d871220d0610f1f76cd682450728586592a61986e4476f570',
 'redis:6.2.7':'6c1bfe51a01964eb6b18e5d93548ca998fcbd4533ffc0f9ff7191c4de0b5763f',
 'thingsvis-server:v1.0.23':'417e88dc078fe14663593dafcda861acba357cb89043d955152f4f582a5d7cd9',
 'thingsvis-studio:v1.0.23':'38a843026448301dc5d5864f254cd29b2242dca0f7ccf5c773952772e60bc448',
}
f=root/'docker-compose.yml'; s=f.read_text()
for name,digest in pins.items():
 old=registry+name
 assert old in s,name
 s=s.replace(old,registry+name.split(':')[0]+'@sha256:'+digest)
s=s.replace('alpine:3.21','alpine@sha256:bc21487101ae47172509130ee1092cc273a831968d64b617776d1f69c81e42ab')
for line in ('    ports:\n    - ${TP_PORT_POSTGRES:-5555}:5432\n','    ports:\n    - ${TP_PORT_REDIS:-6379}:6379\n'):
 assert s.count(line)==1; s=s.replace(line,'')
s,n=re.subn(r'(?m)^(    - )(\$\{(?:HTTP_PORT|TP_PORT_HTTP_ADAPTER|TP_PORT_MODBUS|TP_PORT_BACKEND|TP_PORT_THINGSVIS_API|TP_PORT_THINGSVIS_STUDIO|MQTT_PORT):-\d+\}:\d+)$',r'\g<1>127.0.0.1:\2',s)
assert n==7,n
assert s.endswith('    driver: bridge\n'); s+='    ipam:\n      config:\n      - subnet: 172.31.219.0/24\n'
f.write_text(s)
password=secrets.token_hex(24)
env={
 'COMPOSE_PROJECT_NAME':project,'TP_THINGSVIS_SERVER_CONTAINER':project+'-thingsvis-server','TP_THINGSVIS_STUDIO_CONTAINER':project+'-thingsvis-studio',
 'TP_DEPLOYMENT_ID':project,'TP_BROKER_CELL':project,'TP_BROKER_INSTANCE':project+'-mosquitto','TP_MQTT_CLIENT_ID':project+'-backend',
 'TP_MQTT_USER':'tp-ci-platform','TP_PROTOCOL_MQTT_USER':'tp-ci-protocols',
 'TP_DATABASE_PASSWORD':password,'TP_NATIVE_DB_PASSWORD':password,
 'HTTP_PORT':'58140','TP_PORT_HTTP_ADAPTER':'58141','TP_PORT_MODBUS':'58142','TP_PORT_BACKEND':'58145',
 'TP_PORT_THINGSVIS_API':'58146','TP_PORT_THINGSVIS_STUDIO':'58147','MQTT_PORT':'58148',
 'TP_DEVICE_CONNECTION_ENDPOINT':'mqtt://127.0.0.1:58148',
}
with (root/'.env').open('x') as out:
 for k,v in env.items(): out.write(f'{k}={v}\n')
(root/'.env').chmod(0o600)
# Docker otherwise creates a root-owned bind directory before official Agent startup.
(root/'.tp-agent'/'run').mkdir(parents=True,mode=0o700)
(root/'.tp-agent').chmod(0o700)
print('Prepared release image pins, loopback bindings, separate project and private generated PG credential')
