"""Pure request builders and response validators for exact native CE v1.4.9.
No network function. Later reviewed disposable harness may use actual owner
token and actual API responses; never create synthetic active rows or ACKs.
"""
import datetime as dt, re, uuid
from preflight import normalized,EXPECTED
def need(ok,msg):
 if not ok:raise ValueError(msg)
def ident(v):
 need(isinstance(v,str) and str(uuid.UUID(v))==v,"native ID required")
 return v
def integer(v):
 need(type(v) is int and 0<v<=9007199254740991,"resource version required")
 return v
def envelope(body):
 need(isinstance(body,dict) and "data" in body,"native v2 envelope required")
 return body["data"]
def model_request(name):
 need(re.fullmatch("tp819-(?:fc0[34]|mixed)-[a-z0-9-]{1,40}",name) is not None,"unique lab name required")
 return {"model":{"name":name,"fields":[{"kind":"TELEMETRY","identifier":"fixture_reading","nameI18n":{"default":"Synthetic Modbus reading"},"valueType":{"kind":"INT","constraint":{"min":0,"max":65535}},"access":{"read":True,"write":False,"observe":True}}]}}
def mixed_model_request(name):
 result=model_request(name);fields=result["model"]["fields"];base=fields[0]
 fields[:]=[dict(base,identifier=identifier,nameI18n={"default":identifier}) for identifier in ("holding_value","input_value")]
 return result
def publish_request(create):
 return {"modelID":ident(create["modelID"]),"expectedDraftRevision":integer(create["draftRevision"])}
def provider_pin(provider,artifact_digest,semver):
 need(provider["providerId"]==EXPECTED["provider_id"] and provider["protocols"]==["MODBUS_TCP"] and provider["deviceKinds"]==["standalone"],"wrong official provider")
 need(re.fullmatch("[0-9]+[.][0-9]+[.][0-9]+",semver) is not None,"actual package semver required")
 need(re.fullmatch("[0-9a-f]{64}",artifact_digest) is not None,"actual package digest required")
 need(provider["version"]==semver+"+"+artifact_digest and re.fullmatch("[0-9a-f]{64}",provider["schemaDigest"]) is not None,"provider artifact/schema mismatch")
 return provider["version"],provider["schemaDigest"]
def template_request(name,published,provider,artifact_digest,semver,function=3):
 need(type(function) is int and function in (3,4),"exact read function required")
 # Native template create does NOT accept administrativeState. It is enabled by default.
 model=ident(published["modelID"]);revision=integer(published["publishedRevision"])
 need(published.get("checksum"),"actual publish checksum required")
 v,d=provider_pin(provider,artifact_digest,semver)
 return {"name":name,"configuration":{"deviceKind":"standalone","model":{"modelId":model,"publishedRevision":revision},"access":{"mode":"protocol_connector","protocol":"MODBUS_TCP","providerId":EXPECTED["provider_id"],"providerVersion":v,"schemaDigest":d,"parameters":{"CommandRawList":[{"FunctionCode":function,"Interval":5,"StartingAddress":10,"Quantity":1,"DataType":"uint16","DataIdentifierListStr":"fixture_reading","Endianess":"BIG","EquationListStr":"","DecimalPlacesListStr":""}]},"credentialPolicy":{"kind":"none","autoRegister":False},"onlinePolicy":{"mode":"activity","timeoutSeconds":60},"connectionDirection":"platform_to_device","serviceInstanceId":None},"topicMappings":[],"processingScripts":[],"customFieldDefinitions":[]}}
def mixed_template_request(name,published,provider,artifact_digest,semver):
 result=template_request(name,published,provider,artifact_digest,semver,function=3)
 rows=result["configuration"]["access"]["parameters"]["CommandRawList"]
 base=rows[0];rows[:]=[dict(base,FunctionCode=fc,DataIdentifierListStr=identifier) for fc,identifier in ((3,"holding_value"),(4,"input_value"))]
 return result
def device_request(name,template,owner_raw):
 need(template["tenantId"]==normalized(owner_raw) and template["administrativeState"]=="enabled","template not actual enabled owner resource")
 need(re.fullmatch("tp819-(?:fc0[34]|mixed)-[a-z0-9-]{1,25}",name) is not None,"explicit fixture device identity required")
 return {"name":name,"deviceNumber":name,"deviceKind":"standalone","templateId":ident(template["id"]),"initialAdministrativeState":"enabled","deviceParameters":{"host":"172.31.219.80","port":15020,"unitId":7}}
def inactive_device(device,owner_raw,template_id):
 need(device["tenantId"]==normalized(owner_raw) and device["templateId"]==template_id and device["administrativeState"]=="enabled" and device["activationState"]=="inactive" and device["runtimeRef"] is None,"not exact inactive owner device")
 return ident(device["id"])
def activation_request(device,owner_raw,device_id):
 need(device["id"]==device_id and device["tenantId"]==normalized(owner_raw) and device["activationState"]=="inactive" and device["administrativeState"]=="enabled","activation owner/version mismatch")
 return {"expectedResourceVersion":integer(device["resourceVersion"])}
def operation_id(status,location,body,owner_raw,device_id):
 data=envelope(body)
 need(status==202 and data["tenantId"]==normalized(owner_raw) and data["kind"]=="device_activation" and data["resourceId"]==device_id,"not actual activation receipt")
 i=ident(data["id"]);need(location=="/api/v2/metadata-operations/"+i,"operation location mismatch")
 return i
def active_after_receipt(op,device,owner_raw,device_id,operation):
 need(op["id"]==operation and op["state"]=="succeeded" and op["tenantId"]==normalized(owner_raw) and op["resourceId"]==device_id,"activation receipt not succeeded")
 need(device["id"]==device_id and device["tenantId"]==normalized(owner_raw) and device["activationState"]=="active" and device["administrativeState"]=="enabled","device not actually active")
 ref=device["runtimeRef"]
 need(ref["namespace"]=="community" and ref["externalId"]==device_id,"wrong runtime projection")
def observed(reading,device_id,expected,identifier="fixture_reading"):
 need(isinstance(reading,dict) and reading["deviceId"]==device_id and reading["identifier"]==identifier and reading["kind"]=="telemetry" and type(reading["value"]) in (int,float) and reading["value"]==expected,"actual numeric reading missing")
 t=dt.datetime.fromisoformat(reading["observedAt"].replace("Z","+00:00"))
 need(t.tzinfo is not None,"timezone-aware reading required")
 return t
def distinct_history(body,device_id,expected,identifier="fixture_reading"):
 data=envelope(body); seen={}
 for row in data["items"]:
  if row["identifier"]!=identifier or row["deviceId"]!=device_id or row["value"] not in expected:continue
  seen[row["value"]]=observed(row,device_id,row["value"],identifier)
 need(set(seen)==set(expected) and len(set(seen.values()))==len(expected),"distinct real history samples missing")
 return seen
def mixed_history(body,device_id,expected,identifier):
 rows=envelope(body)["items"]
 need(isinstance(rows,list) and all(r["identifier"]==identifier and r["deviceId"]==device_id and r["value"] in expected for r in rows),"unexpected or swapped mixed history sample")
 return distinct_history(body,device_id,expected,identifier)
def mixed_current(data,device_id,expected):
 need(isinstance(data,dict) and data.get("total")==2 and len(data.get("items",[]))==2,"both exact current rows required")
 rows=data["items"]
 need({r["identifier"] for r in rows}==set(expected),"missing or duplicate mixed identifier")
 return {r["identifier"]:observed(r,device_id,expected[r["identifier"]],r["identifier"]) for r in rows}
def disable_request(device,owner_raw,device_id,etag):
 need(device["id"]==device_id and device["tenantId"]==normalized(owner_raw) and device["administrativeState"]=="enabled","foreign/stale device")
 need(isinstance(etag,str) and re.fullmatch(r'"[^"\r\n]+"',etag) is not None,"actual strong If-Match ETag required")
 return {"state":"disabled"}
