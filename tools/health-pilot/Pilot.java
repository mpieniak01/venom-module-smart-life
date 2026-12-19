package local.venom.healthpilot.sync;

import android.app.Activity;
import android.content.*;
import android.database.Cursor;
import android.health.connect.*;
import android.health.connect.datatypes.*;
import android.health.connect.datatypes.units.*;
import android.net.Uri;
import android.os.*;
import android.widget.*;
import java.time.*;
import java.util.concurrent.*;
import java.io.*;
import org.json.*;

public class Pilot extends Activity {
    static final String P="android.permission.health.";
    static final String[] TYPES="HEART_RATE OXYGEN_SATURATION SLEEP STEPS DISTANCE ACTIVE_CALORIES_BURNED TOTAL_CALORIES_BURNED EXERCISE RESTING_HEART_RATE WEIGHT BODY_TEMPERATURE HEART_RATE_VARIABILITY RESPIRATORY_RATE".split(" ");
    TextView state;
    public void onCreate(Bundle b){
        super.onCreate(b);
        LinearLayout l=new LinearLayout(this);
        l.setOrientation(1); l.setPadding(44,120,44,48);
        TextView heading=new TextView(this); heading.setTextSize(24);
        heading.setText("Venom Health Pilot · Wi-Fi"); l.addView(heading);
        state=new TextView(this); state.setTextSize(17); l.addView(state);
        Button allow=new Button(this); allow.setText("1. Wybierz dane Health Connect");
        allow.setOnClickListener(v -> {
            String[] a=TYPES.clone();
            for(int i=0;i<a.length;i++)a[i]=P+"READ_"+a[i];
            requestPermissions(a,1);
        }); l.addView(allow);
        Button bg=new Button(this); bg.setText("2. Zezwól na odczyt w tle");
        bg.setOnClickListener(v->requestPermissions(new String[]{P+"READ_HEALTH_DATA_IN_BACKGROUND"},2));
        l.addView(bg);
        TextView help=new TextView(this);
        help.setText("Pomiary z ostatnich 72 godzin pobiera sparowany komputer na potrzeby analiz w lokalnej bazie Venom. Aplikacja nie wysyła danych do internetu, nie zapisuje ich na telefonie i nie zmienia Health Connect. Połączenie ADB umożliwia odczyt także innym autoryzowanym komputerom. Uprawnienia można cofnąć w Health Connect.");
        l.addView(help);ScrollView view=new ScrollView(this);view.addView(l);setContentView(view);
    }
    protected void onResume(){
        super.onResume();int n=0;
        for(String t:TYPES) if(checkSelfPermission(P+"READ_"+t)==0)n++;
        state.setText("\nDostęp do danych: "+n+" / "+TYPES.length+"\nOdczyt w tle: "+
            (checkSelfPermission(P+"READ_HEALTH_DATA_IN_BACKGROUND")==0?"tak":"nie")+"\n");
    }
    public static class Bridge extends ContentProvider {
        public boolean onCreate(){return true;}
        public String getType(Uri u){return "application/json";}
        public Cursor query(Uri u,String[] p,String s,String[] a,String o){throw new UnsupportedOperationException();}
        public Uri insert(Uri u,ContentValues v){throw new UnsupportedOperationException();}
        public int update(Uri u,ContentValues v,String s,String[] a){throw new UnsupportedOperationException();}
        public int delete(Uri u,String s,String[] a){throw new UnsupportedOperationException();}
        public ParcelFileDescriptor openFile(Uri uri,String mode) throws FileNotFoundException {
            if(Binder.getCallingUid()!=2000 || !"r".equals(mode) || !"/snapshot".equals(uri.getPath()))
                throw new SecurityException();
            return openPipeHelper(uri,"application/json",null,null,(fd,u,m,b,arg)->{
                try(OutputStream out=new ParcelFileDescriptor.AutoCloseOutputStream(fd)){
                    out.write(new Export(getContext()).build().toString().getBytes("UTF-8"));
                }catch(Exception ignored){ /* empty pipe is treated as a failed read */ }
            });
        }
    }
    static class Export {
        final Context ctx;
        final HealthConnectManager hc;
        final Instant end=Instant.now();
        final JSONObject data=new JSONObject(), errors=new JSONObject();
        Export(Context c){ctx=c;hc=c.getSystemService(HealthConnectManager.class);}
        static TimeInstantRangeFilter range(Instant a,Instant b){
            return new TimeInstantRangeFilter.Builder().setStartTime(a).setEndTime(b).build();
        }
        static class Wait<T> extends CompletableFuture<T> implements OutcomeReceiver<T,HealthConnectException>{
            public void onResult(T value){complete(value);}
            public void onError(HealthConnectException e){completeExceptionally(e);}
        }
        interface Encode<T>{void add(T r,JSONObject item,JSONArray list)throws Exception;}
        <T extends android.health.connect.datatypes.Record> void read(String type,String name,Class<T> cls,Encode<T> fn)throws Exception{
            if(ctx.checkSelfPermission(P+"READ_"+type)!=0){errors.put(name,"permission");return;}
            try{
                JSONArray list=new JSONArray();long token=-1;
                do {
                    ReadRecordsRequestUsingFilters.Builder<T> req=new ReadRecordsRequestUsingFilters.Builder<>(cls);
                    req.setTimeRangeFilter(range(end.minusSeconds(259200),end));
                    if(token!=-1) req.setPageToken(token);
                    Wait<ReadRecordsResponse<T>> w=new Wait<>();hc.readRecords(req.build(),Runnable::run,w);
                    ReadRecordsResponse<T> page=w.get(8,TimeUnit.SECONDS);
                    for(T r:page.getRecords()){
                        JSONObject item=new JSONObject().put("source",r.getMetadata().getDataOrigin().getPackageName()).put("uuid",r.getMetadata().getId());
                        if(r instanceof InstantRecord)item.put("time",((InstantRecord)r).getTime().toString());
                        if(r instanceof IntervalRecord) interval(item,(IntervalRecord)r);
                        fn.add(r,item,list);
                    }
                    token=page.getNextPageToken();
                }while(token!=-1);
                data.put(name,list);
            }catch(Exception e){errors.put(name,e.getClass().getSimpleName());}
        }
        static void interval(JSONObject o,IntervalRecord r)throws Exception{
            o.put("start_time",r.getStartTime().toString()).put("end_time",r.getEndTime().toString());
        }
        <T> T total(AggregationType<T> type,TimeInstantRangeFilter filter)throws Exception{
            Wait<AggregateRecordsResponse<T>> w=new Wait<>();
            hc.aggregate(new AggregateRecordsRequest.Builder<T>(filter).addAggregationType(type).build(),Runnable::run,w);
            return w.get(8,TimeUnit.SECONDS).get(type);
        }
        JSONObject build()throws Exception{
            data.put("source","health_connect").put("sequence",0).put("timestamp",end.toString())
                .put("timezone",ZoneId.systemDefault().getId()).put("errors",errors);
            if(ctx.checkSelfPermission(P+"READ_HEALTH_DATA_IN_BACKGROUND")!=0){
                errors.put("background","permission");return data;
            }
            read("HEART_RATE","heart_rate",HeartRateRecord.class,(r,i,l)->{
                for(HeartRateRecord.HeartRateSample s:r.getSamples())
                    l.put(new JSONObject().put("source",i.getString("source")).put("uuid",i.getString("uuid")+"#"+s.getTime().toEpochMilli())
                        .put("time",s.getTime().toString()).put("bpm",s.getBeatsPerMinute()));
            });
            read("OXYGEN_SATURATION","oxygen_saturation",OxygenSaturationRecord.class,(r,i,l)->l.put(i.put("percentage",r.getPercentage().getValue())));
            read("STEPS","steps",StepsRecord.class,(r,i,l)->l.put(i.put("count",r.getCount())));
            read("DISTANCE","distance",DistanceRecord.class,(r,i,l)->l.put(i.put("meters",r.getDistance().getInMeters())));
            read("ACTIVE_CALORIES_BURNED","active_calories",ActiveCaloriesBurnedRecord.class,(r,i,l)->l.put(i.put("calories",r.getEnergy().getInCalories()/1000)));
            read("TOTAL_CALORIES_BURNED","total_calories",TotalCaloriesBurnedRecord.class,(r,i,l)->l.put(i.put("calories",r.getEnergy().getInCalories()/1000)));
            read("RESTING_HEART_RATE","resting_heart_rate",RestingHeartRateRecord.class,(r,i,l)->l.put(i.put("bpm",r.getBeatsPerMinute())));
            read("WEIGHT","weight",WeightRecord.class,(r,i,l)->l.put(i.put("kilograms",r.getWeight().getInGrams()/1000)));
            read("BODY_TEMPERATURE","body_temperature",BodyTemperatureRecord.class,(r,i,l)->l.put(i.put("celsius",r.getTemperature().getInCelsius())));
            read("HEART_RATE_VARIABILITY","heart_rate_variability",HeartRateVariabilityRmssdRecord.class,(r,i,l)->l.put(i.put("heart_rate_variability_millis",r.getHeartRateVariabilityMillis())));
            read("RESPIRATORY_RATE","respiratory_rate",RespiratoryRateRecord.class,(r,i,l)->l.put(i.put("rate",r.getRate())));
            read("EXERCISE","exercise",ExerciseSessionRecord.class,(r,i,l)->l.put(i.put("type","exercise_"+r.getExerciseType()).put("duration_seconds",Duration.between(r.getStartTime(),r.getEndTime()).getSeconds())));
            read("SLEEP","sleep",SleepSessionRecord.class,(r,i,l)->{
                JSONArray stages=new JSONArray();
                String[] names={"unknown","awake","sleeping","out_of_bed","light","deep","rem","awake_in_bed"};
                for(SleepSessionRecord.Stage s:r.getStages()){
                    int code=s.getType();
                    stages.put(new JSONObject().put("start_time",s.getStartTime().toString()).put("end_time",s.getEndTime().toString()).put("stage",code>=0&&code<names.length?names[code]:"unknown"));
                }
                l.put(i.put("session_end_time",r.getEndTime().toString()).put("duration_seconds",Duration.between(r.getStartTime(),r.getEndTime()).getSeconds()).put("stages",stages));
            });
            JSONArray daily=new JSONArray();
            ZoneId zone=ZoneId.systemDefault();
            for(int n=0;n<3;n++){
                LocalDate d=end.atZone(zone).toLocalDate().minusDays(n);
                TimeInstantRangeFilter f=range(d.atStartOfDay(zone).toInstant(),n==0?end:d.plusDays(1).atStartOfDay(zone).toInstant());
                JSONObject row=new JSONObject().put("date",d.toString());
                try{
                    Long steps=total(StepsRecord.STEPS_COUNT_TOTAL,f);
                    Length dist=total(DistanceRecord.DISTANCE_TOTAL,f);
                    Energy active=total(ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL,f);
                    Energy all=total(TotalCaloriesBurnedRecord.ENERGY_TOTAL,f);
                    if(steps!=null)row.put("steps",steps);
                    if(dist!=null)row.put("distance_meters",dist.getInMeters());
                    if(active!=null)row.put("active_calories",active.getInCalories()/1000);
                    if(all!=null)row.put("total_calories",all.getInCalories()/1000);
                    daily.put(row);
                }catch(Exception e){errors.put("daily_totals",e.getClass().getSimpleName());}
            }
            return data.put("daily_totals",daily);
        }
    }
}