'''Portable exports of the currently authorized adventure's contents.'''
from .models import Destination, AdventureTask, DestinationTask, JournalEntry, PackingItem
from .travel_helpers import budget_data, money


def trip_snapshot(adventure):
    '''No account credentials, memberships or recovery information are exported.'''
    destinations = []
    for destination in Destination.objects.filter(adventure=adventure).order_by('arrival_date','pk'):
        journals = []
        for entry in JournalEntry.objects.filter(destination=destination).order_by('timestamp','pk'):
            journals.append({'id':entry.pk, 'title':entry.title, 'date':entry.timestamp, 'text':entry.text, 'media':[{'caption':m.caption, 'url':m.media.url if m.media else '', 'type':m.get_media_type()} for m in entry.get_all_media()]})
        destinations.append({'id':destination.pk, 'name':destination.location, 'city':destination.city, 'region':destination.region, 'country':destination.get_country_display(), 'start':destination.arrival_date, 'end':destination.departure_date, 'notes':destination.notes, 'tasks':list(DestinationTask.objects.filter(destination=destination).values('task','isCompleted','isHighPriority')), 'journals':journals})
    items = []
    for item in adventure.get_all_itinerary_items():
        fields = ['location','final_location','start_datetime','end_datetime','booking_status','website','notes','address','departure_address','arrival_address','provider','service_number','seat','travel_class','departure_terminal','arrival_terminal','baggage','boarding_instructions','lounge_notes','accommodation_type','room_type','contact_phone','contact_email','late_checkout','late_checkout_time','late_checkout_instructions','other_amenities','departure_airport','arrival_airport','payment_due','cancel_by']
        values = {field:getattr(item,field) for field in fields if hasattr(item,field)}
        values.update({'id':item.pk,'kind':item._meta.model_name,'destination_id':item.destination_id,'price':money(item.actual_cost if item.actual_cost is not None else item.price),'paid':money(item.actual_cost if item.actual_cost is not None else item.price) if item.booking_status=='confirmed' else item.amount_paid,'url':item.get_absolute_url()})
        if hasattr(item,'get_amenities_display'):
            values['amenities']=item.get_amenities_display()
        items.append(values)
    return {'format_version':1, 'adventure':{'title':adventure.title,'start':adventure.start_date,'end':adventure.end_date,'budget':money(adventure.budget),'notes':adventure.notes,'completed':adventure.isCompleted},'destinations':destinations,'itinerary':items,'tasks':list(AdventureTask.objects.filter(adventure=adventure).values('task','isCompleted','isHighPriority')),'packing':list(PackingItem.objects.filter(adventure=adventure).values('item','item_type','isPacked','notes')),'budget':budget_data(adventure)}


def trip_table_records(data):
    '''A readable spreadsheet: one record per row, consistent typed columns.'''
    from datetime import datetime, date
    from django.utils import timezone
    from .models import ItineraryItem
    statuses = dict(ItineraryItem.BOOKING_CHOICES)
    def when(value):
        if isinstance(value, datetime):
            value = timezone.localtime(value) if timezone.is_aware(value) else value
            return value.strftime('%Y-%m-%d %H:%M %Z').strip()
        if isinstance(value, date):
            return value.isoformat()
        return value or ''
    columns = ['Section', 'Destination', 'Name', 'Starts', 'Ends', 'Type / category', 'Booking / completion', 'Cost ($)', 'Paid ($)', 'Still to pay ($)', 'Address / departure', 'Arrival location', 'Company', 'Flight / service', 'Seat', 'Class / room', 'Website', 'Notes', 'Pay-later deadline', 'Free cancellation deadline']
    yield columns
    def row(section, destination='', name='', start='', end='', category='', status='', cost='', paid='', address='', arrival='', company='', service='', seat='', room='', website='', notes='', payment_due='', cancel_by=''):
        due = max(money(cost)-money(paid), 0) if cost != '' and paid != '' else ''
        return [section,destination,name,when(start),when(end),category,status,cost,paid,due,address,arrival,company,service,seat,room,website,notes,when(payment_due),when(cancel_by)]
    trip=data['adventure']
    yield row('Trip',name=trip['title'],start=trip['start'],end=trip['end'],status='Completed' if trip['completed'] else 'Planned',notes=trip['notes'])
    names={d['id']:d['name'] for d in data['destinations']}
    for d in data['destinations']:
        yield row('Destination',d['name'],', '.join(filter(None,[d['city'],d['region'],d['country']])),d['start'],d['end'],notes=d['notes'])
    for item in sorted(data['itinerary'],key=lambda x:x['start_datetime']):
        title=item['location']+(' → '+item.get('final_location','') if item['kind']=='transportation' else '')
        category={'lodging':'Accommodation','activity':'Activity','transportation':'Transportation'}[item['kind']]
        yield row('Itinerary',names[item['destination_id']],title,item['start_datetime'],item['end_datetime'],category,statuses.get(item['booking_status'],item['booking_status']),item['price'],item['paid'],item.get('address',item.get('departure_address','')),item.get('arrival_address',''),item.get('provider',''),item.get('service_number',''),item.get('seat',''),item.get('room_type',item.get('travel_class','')),item.get('website',''),item.get('notes',''),item.get('payment_due',''),item.get('cancel_by',''))
    for expense in data['budget']['rows']:
        if expense['kind']=='extra':
            yield row('Extra expense',name=expense['title'],category=expense['category'].replace('_',' ').title(),cost=expense['cost'],paid=expense['paid'],notes=expense['notes'])
    yield row('Budget summary',name='Budget limit',cost=trip['budget'])
    totals=data['budget']['totals']
    yield row('Budget summary',name='Total planned cost',cost=totals['total'],paid=totals['paid'])
    yield row('Budget summary',name='Budget remaining',cost=totals['remaining'])
    for d in data['destinations']:
        for task in d['tasks']:
            yield row('Task',d['name'],task['task'],status='Done' if task['isCompleted'] else 'To do',notes='High priority' if task['isHighPriority'] else '')
        for entry in d['journals']:
            yield row('Journal',d['name'],entry['title'],entry['date'],notes=entry['text'])
            for media in entry['media']:
                yield row('Journal media',d['name'],entry['title'],category=media['type'],website=media['url'],notes=media['caption'])
    for item in data['packing']:
        yield row('Packing',name=item['item'],category=item['item_type'].replace('_',' ').title(),status='Packed' if item['isPacked'] else 'To pack',notes=item['notes'])
    for task in data['tasks']:
        yield row('Task',name=task['task'],status='Done' if task['isCompleted'] else 'To do',notes='High priority' if task['isHighPriority'] else '')


def safe_csv_cell(value):
    '''Prevent user-authored text from being interpreted as spreadsheet formulas.'''
    if isinstance(value,str) and (value.lstrip().startswith(('=','+','-','@')) or value.startswith(('\t','\r','\n'))):
        return "'"+value
    return value


def csv_records(data):
    '''The single CSV is a compact itinerary, not unrelated record types mixed together.'''
    rows = list(trip_table_records(data))
    columns = [1,2,3,4,5,6,7,8,9,10,11,16,17,18,19]
    yield [rows[0][index] for index in columns]
    for row in rows[1:]:
        if row[0] == 'Itinerary':
            yield [row[index] for index in columns]


def trip_spreadsheets(data):
    '''Separate CSV tables inside a ZIP; every table has its own relevant columns.'''
    import csv, io, zipfile
    rows = list(trip_table_records(data))
    sections = [
        ('trip', ['Trip'], [2,3,4,6,17]),
        ('destinations', ['Destination'], [1,2,3,4,17]),
        ('itinerary', ['Itinerary'], list(range(1,20))),
        ('budget', ['Extra expense','Budget summary'], [0,2,5,7,8,9,17]),
        ('tasks', ['Task'], [1,2,6,17]),
        ('packing', ['Packing'], [2,5,6,17]),
        ('journals', ['Journal'], [1,2,3,17]),
        ('media', ['Journal media'], [1,2,5,16,17]),
    ]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as archive:
        for name, kinds, columns in sections:
            output=io.StringIO()
            writer=csv.writer(output)
            writer.writerow([rows[0][index] for index in columns])
            for row in rows[1:]:
                if row[0] in kinds:
                    writer.writerow([safe_csv_cell(row[index]) for index in columns])
            archive.writestr(name+'.csv', '\ufeff'+output.getvalue())
    return buffer.getvalue()
