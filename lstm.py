import torch
import torch.nn as nn
import numpy as np
import pandas as pd
from sklearn.preprocessing import MinMaxScaler

# ===== 读取数据 =====
df = pd.read_csv("lstm.csv")

# ===== 简单湿度代理模型 =====
# rain增加湿度，温度降低湿度
df["soil_proxy"] = 0.6*df["rain"] - 0.03*df["temp"] + 50

data = df[["soil_proxy","temp","rain"]].values

scaler = MinMaxScaler()
data = scaler.fit_transform(data)

# ===== 构造序列 =====
seq_len=24

X=[]
Y=[]

for i in range(len(data)-seq_len):
    X.append(data[i:i+seq_len])
    Y.append(data[i+seq_len][0]) # 预测湿度代理

X=np.array(X)
Y=np.array(Y)

X=torch.tensor(X,dtype=torch.float32)
Y=torch.tensor(Y,dtype=torch.float32).unsqueeze(1)

# ===== LSTM模型 =====
class LSTM(nn.Module):
    def __init__(self):
        super().__init__()
        self.lstm=nn.LSTM(3,64,batch_first=True)
        self.fc=nn.Linear(64,1)

    def forward(self,x):
        out,_=self.lstm(x)
        return self.fc(out[:,-1,:])

model=LSTM()

opt=torch.optim.Adam(model.parameters(),lr=0.005)
loss_fn=nn.MSELoss()

# ===== 训练 =====
for e in range(40):
    pred=model(X)
    loss=loss_fn(pred,Y)

    opt.zero_grad()
    loss.backward()
    opt.step()

    if e%10==0:
        print("Epoch",e,"Loss",loss.item())

# ===== 预测未来24小时 =====
last=X[-1].unsqueeze(0)

future=[]

for _ in range(24):
    p=model(last)

    future.append(p.item())

    new=torch.cat([last[:,1:,:],
                   torch.zeros(1,1,3)],dim=1)
    new[0,-1,0]=p # 只更新湿度代理
    last=new

future=np.array(future)

print("\nPredicted soil index next 24h:")
print(future)

# ===== 灌溉建议 =====
if future.min()<0.3:
    print("\n⚠️ Irrigation recommended soon")
elif future.mean()<0.4:
    print("\n💧 Light irrigation suggested")
else:
    print("\n✅ No irrigation needed")
