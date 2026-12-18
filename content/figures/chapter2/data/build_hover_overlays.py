"""Create native-PDF readouts from existing points; never interpolate plot values."""
from pathlib import Path
import argparse
import json
import math

HOTSPOT_BP = 8.0

VISIBLE_LABELS = json.loads(Path(__file__).with_name('hover_visible_labels.json').read_text())


def visible_labels(mapping, index):
    labels = VISIBLE_LABELS[mapping['figure_id']][index]
    assert set(labels) == {'legend', 'x_axis', 'y_axis'}
    assert all(isinstance(v, str) and v and '\n' not in v and '\r' not in v for v in labels.values())
    return labels


def strict_readout(labels, x, y):
    """The only PDF tooltip serializer: one visible name and two axis values."""
    if not all(math.isfinite(float(value)) for value in (x,y)):
        raise ValueError('Nonfinite displayed coordinate')
    return f"{labels['legend']}\n{labels['x_axis']} = {x:.10g}\n{labels['y_axis']} = {y:.10g}"



def _visible_hotspot(point, series, half_size_source_bp):
    """Require the whole hit rectangle to be visible, not just its center."""
    if not point.get('visible', True):
        return False
    x, y = point['x_pdf'], point['y_pdf']
    circle = series.get('clip_circle_pdf')
    if circle:
        radius = circle['r'] - circle.get('border_width_bp', 0) / 2
        if (abs(x-circle['cx'])+half_size_source_bp)**2 + (abs(y-circle['cy'])+half_size_source_bp)**2 > radius**2:
            return False
    for circle in series.get('occlusion_circles_pdf', []):
        radius = circle['r'] + circle.get('border_width_bp', 0) / 2
        dx = max(abs(x-circle['cx'])-half_size_source_bp, 0)
        dy = max(abs(y-circle['cy'])-half_size_source_bp, 0)
        if dx*dx+dy*dy <= radius*radius:
            return False
    return True


def grid_overlay(mapping, min_distance_bp=9.0, display_width_bp=None):
    width, height = mapping['width_bp'], mapping['height_bp']
    display_width_bp = display_width_bp or width
    scale = display_width_bp / width
    points = mapping['grid_points']
    if not points:
        raise ValueError('Grid mapping contains no source nodes')
    if min_distance_bp < HOTSPOT_BP:
        raise ValueError('Grid hotspot separation must prevent overlap')
    for point in points:
        if not all(math.isfinite(float(point[k])) for k in ('x','t','H','x_pdf','y_pdf')):
            raise ValueError('Nonfinite grid source point')
    required = sorted({0, len(points)-1,
                       min(range(len(points)),key=lambda i:points[i]['H']),
                       max(range(len(points)),key=lambda i:points[i]['H'])})
    groups = []
    def close(i,j):
        return (abs(points[i]['x_pdf']-points[j]['x_pdf'])*scale < min_distance_bp and
                abs(points[i]['y_pdf']-points[j]['y_pdf'])*scale < min_distance_bp)
    for i in required:
        group = next((g for g in groups if close(i,g['anchor'])),None)
        if group is None:groups.append({'anchor':i,'indices':[i]})
        else:group['indices'].append(i)
    for i in range(len(points)):
        if i in required:continue
        if not any(close(i,g['anchor']) for g in groups):
            groups.append({'anchor':i,'indices':[i]})
    groups.sort(key=lambda g:g['anchor'])
    records=[];lines=['% Native PDF readouts from selected original grid nodes; no interpolation.']
    config=visible_labels(mapping,0)
    label=config['legend']
    labels={k:mapping.get(k+'_label',k)+((' / '+mapping[k+'_unit']) if mapping.get(k+'_unit') else '') for k in ('x','t','H')}
    for group in groups:
        point=points[group['anchor']]
        xn,yn=point['x_pdf']/width,point['y_pdf']/height
        if not 0<=xn<=1 or not 0<=yn<=1:
            raise ValueError('Grid point outside figure')
        tooltip=strict_readout(config,point['x'],point['t'])
        samples=[dict(points[index]) for index in group['indices']]
        encoded='FEFF'+tooltip.encode('utf-16-be').hex().upper()
        lines.append(f'\\CHoverPointSized{{{xn:.10f}}}{{{yn:.10f}}}{{{HOTSPOT_BP:.6f}}}{{{encoded}}}')
        records.append({'series_index':0,'series_label':label,'anchor_source_index':group['anchor'],
          'source_indices':group['indices'],'x_display_bp':point['x_pdf']*scale,
          'y_display_bp':point['y_pdf']*scale,'x_normalized':xn,'y_normalized':yn,
          'tooltip':tooltip,'display_tooltip':tooltip,'samples':samples,
          'hotspot_size_bp':HOTSPOT_BP,'source_file':mapping['source_file'],
          'overlapping_hotspot_indices':[]})
    for i,a in enumerate(records):
        for b in records[i+1:]:
            assert abs(a['x_display_bp']-b['x_display_bp'])>=HOTSPOT_BP or abs(a['y_display_bp']-b['y_display_bp'])>=HOTSPOT_BP
    selected={i for g in groups for i in g['indices']}
    stats={'label':label,'input_points':mapping['total_grid_points'],
      'mapped_source_nodes':len(points),'interactive_original_points':len(selected),
      'hotspots':len(records),'grouped_endpoint_extrema_hotspots':sum(len(g['indices'])>1 for g in groups),
      'hotspot_size_bp':HOTSPOT_BP,'all_points_retained':False,'required_source_indices':required,
      'retained_required_source_indices':sorted(set(required)&selected),'same_series_overlap_pairs':0}
    return '\n'.join(lines)+'\n',{'figure_id':mapping['figure_id'],'pdf_canvas_width_bp':width,'pdf_canvas_height_bp':height,'kind':'grid',
      'input_points':mapping['total_grid_points'],'mapped_source_nodes':len(points),
      'interactive_original_points':len(selected),'hotspots':len(records),
      'min_distance_bp':min_distance_bp,'display_width_bp':display_width_bp,
      'hotspot_size_bp':HOTSPOT_BP,'series':[stats],'cross_series_overlap_pairs':[],
      'hotspot_records':records,'grid_shape':mapping['grid_shape']}


def overlay(mapping, min_distance_bp=9.0, display_width_bp=None):
    if mapping.get('kind') == 'grid':
        return grid_overlay(mapping,min_distance_bp,display_width_bp)
    width, height = mapping['width_bp'], mapping['height_bp']
    display_width_bp = display_width_bp or width
    scale = display_width_bp / width
    lines = ['% Generated from existing point-map data; the full-data plotted curve is unchanged.',
             '% Native PDF tooltip hotspots. PDF coordinates: normalized, bottom-left origin.']
    default_x = next((s.get('x_label') for s in mapping['series'] if s.get('x_label')), 'x')
    default_y = next((s.get('y_label') for s in mapping['series'] if s.get('y_label')), 'y')
    hotspot_records, series_stats = [], []
    for si, series in enumerate(mapping['series']):
        config=visible_labels(mapping,si)
        series=dict(series,label=config['legend'],x_label=config['x_axis'],y_label=config['y_axis'])
        valid = [dict(p, _source_index=p.get('source_index',source_i))
                 for source_i,p in enumerate(series['points'])
                 if all(math.isfinite(float(p[k])) for k in ('x','y','x_pdf','y_pdf'))]
        source_finite_count = len(valid)
        valid = [p for p in valid if _visible_hotspot(p,series,HOTSPOT_BP/(2*scale))]
        excluded_count = source_finite_count-len(valid)
        if not valid:
            continue
        keep_all = series['label'] == '壁面温度'
        hotspot_size = HOTSPOT_BP
        if keep_all and len(valid) > 1:
            nearest = min(max(abs(a['x_pdf']-b['x_pdf']),abs(a['y_pdf']-b['y_pdf']))*scale
                          for i,a in enumerate(valid) for b in valid[i+1:])
            if nearest <= 0:
                raise ValueError('Duplicate wall-temperature coordinates need explicit grouping')
            hotspot_size = min(HOTSPOT_BP, nearest*.85)
        # Always retain the two endpoints and the global y minimum/maximum.
        required = sorted({0,len(valid)-1,min(range(len(valid)),key=lambda i:valid[i]['y']),
                           max(range(len(valid)),key=lambda i:valid[i]['y'])})
        groups = []
        def collision(a, b, separation):
            return (abs(valid[a]['x_pdf']-valid[b]['x_pdf'])*scale < separation and
                    abs(valid[a]['y_pdf']-valid[b]['y_pdf'])*scale < separation)
        if min_distance_bp <= 0 or keep_all:
            groups = [{'anchor':i, 'indices':[i]} for i in range(len(valid))]
        else:
            if min_distance_bp < HOTSPOT_BP:
                raise ValueError('Minimum spacing must be at least the hotspot width')
            # Nearby compulsory points share one readout, with each exact x/y listed.
            # The hotspot is anchored to an actual point, never an invented average.
            for i in required:
                near = next((g for g in groups if collision(i,g['anchor'],min_distance_bp)),None)
                if near is None:
                    groups.append({'anchor':i, 'indices':[i]})
                else:
                    near['indices'].append(i)
            for i in range(len(valid)):
                if i in required:
                    continue
                if not any(collision(i,g['anchor'],min_distance_bp) for g in groups):
                    groups.append({'anchor':i, 'indices':[i]})
        groups.sort(key=lambda g:g['anchor'])
        before = len(hotspot_records)
        for group in groups:
            point = valid[group['anchor']]
            xn,yn = point['x_pdf']/width,point['y_pdf']/height
            if not 0<=xn<=1 or not 0<=yn<=1:
                raise ValueError(f'Point outside PDF MediaBox: {point}')
            text = strict_readout(config,point['x'],point['y'])
            hotspot_records.append({'series_index':si,'series_label':series['label'],
              'anchor_source_index':valid[group['anchor']]['_source_index'],'source_indices':sorted(valid[k]['_source_index'] for k in group['indices']),
              'x_display_bp':point['x_pdf']*scale,'y_display_bp':point['y_pdf']*scale,
              'x_normalized':xn,'y_normalized':yn, 'tooltip':text,
              'hotspot_size_bp':hotspot_size,
              'samples':[{'x':valid[k]['x'],'y':valid[k]['y'],'source_index':valid[k]['_source_index']} for k in sorted(group['indices'])],
              'x_label':series.get('x_label') or default_x,'y_label':series.get('y_label') or default_y,
              'source_file':series['source_file']})
        mine=hotspot_records[before:]
        same_pairs=[(a,b) for a in range(len(mine)) for b in range(a+1,len(mine))
                    if abs(mine[a]['x_display_bp']-mine[b]['x_display_bp'])<hotspot_size
                    and abs(mine[a]['y_display_bp']-mine[b]['y_display_bp'])<hotspot_size]
        if min_distance_bp > 0 and same_pairs:
            raise AssertionError('Same-series hotspots overlap')
        selected={i for g in groups for i in g['indices']}
        assert set(required)<=selected
        series_stats.append({'label':series['label'],'input_points':source_finite_count,
          'interactive_original_points':len(selected),'hotspots':len(groups),
          'grouped_endpoint_extrema_hotspots':sum(len(g['indices'])>1 for g in groups),
          'hotspot_size_bp':hotspot_size,'all_points_retained':keep_all,
          'required_source_indices':[valid[k]['_source_index'] for k in required],
          'retained_required_source_indices':sorted(valid[k]['_source_index'] for k in set(required)&selected),
          'same_series_overlap_pairs':len(same_pairs)})
        if excluded_count:
            series_stats[-1]['excluded_hidden_or_edge_points']=excluded_count
    cross=[]
    for i,a in enumerate(hotspot_records):
        for j in range(i+1,len(hotspot_records)):
            b=hotspot_records[j]
            if a['series_index']!=b['series_index'] and abs(a['x_display_bp']-b['x_display_bp'])<(a['hotspot_size_bp']+b['hotspot_size_bp'])/2 and abs(a['y_display_bp']-b['y_display_bp'])<(a['hotspot_size_bp']+b['hotspot_size_bp'])/2:
                cross.append([i,j])
    # Crossing fields stay independent; no neighboring values or metadata are serialized.
    for record in hotspot_records:
        tooltip=record['tooltip']
        record['display_tooltip']=tooltip
        record['overlapping_hotspot_indices']=[]
        encoded='FEFF'+tooltip.encode('utf-16-be').hex().upper()
        xn,yn,size=record['x_normalized'],record['y_normalized'],record['hotspot_size_bp']
        lines.append(f'\\CHoverPointSized{{{xn:.10f}}}{{{yn:.10f}}}{{{size:.6f}}}{{{encoded}}}')
    return '\n'.join(lines)+'\n', {'figure_id':mapping['figure_id'],'pdf_canvas_width_bp':width,'pdf_canvas_height_bp':height,
       'input_points':sum(s['input_points'] for s in series_stats),
       'interactive_original_points':sum(s['interactive_original_points'] for s in series_stats),
       'hotspots':len(hotspot_records),'min_distance_bp':min_distance_bp,
       'display_width_bp':display_width_bp,'hotspot_size_bp':HOTSPOT_BP,
       'series':series_stats,'cross_series_overlap_pairs':cross,'hotspot_records':hotspot_records}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mapping',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--min-distance-bp',type=float,default=9.0);p.add_argument('--display-width-bp',type=float)
    a=p.parse_args();text,report=overlay(json.loads(a.mapping.read_text()),a.min_distance_bp,a.display_width_bp)
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(text)
    a.output.with_suffix('.report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k not in ('hotspot_records','cross_series_overlap_pairs')},ensure_ascii=False))
