export namespace config {
	
	export class Credentials {
	    aws_access_key_id: string;
	    aws_secret_access_key: string;
	    endpoint_url: string;
	    region_name: string;
	
	    static createFrom(source: any = {}) {
	        return new Credentials(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.aws_access_key_id = source["aws_access_key_id"];
	        this.aws_secret_access_key = source["aws_secret_access_key"];
	        this.endpoint_url = source["endpoint_url"];
	        this.region_name = source["region_name"];
	    }
	}
	export class Profile {
	    raw_cfg: string;
	    verify_ssl: boolean;
	    last_bucket: string;
	
	    static createFrom(source: any = {}) {
	        return new Profile(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.raw_cfg = source["raw_cfg"];
	        this.verify_ssl = source["verify_ssl"];
	        this.last_bucket = source["last_bucket"];
	    }
	}
	export class UIState {
	    geometry?: string;
	    zoomed?: boolean;
	    sidebar: boolean;
	    sidebar_w: number;
	    inspector: boolean;
	    inspector_w: number;
	    theme: string;
	    col_widths?: Record<string, number>;
	
	    static createFrom(source: any = {}) {
	        return new UIState(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.geometry = source["geometry"];
	        this.zoomed = source["zoomed"];
	        this.sidebar = source["sidebar"];
	        this.sidebar_w = source["sidebar_w"];
	        this.inspector = source["inspector"];
	        this.inspector_w = source["inspector_w"];
	        this.theme = source["theme"];
	        this.col_widths = source["col_widths"];
	    }
	}
	export class StoreData {
	    last_profile?: string;
	    profiles: Record<string, Profile>;
	    ui: UIState;
	
	    static createFrom(source: any = {}) {
	        return new StoreData(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.last_profile = source["last_profile"];
	        this.profiles = this.convertValues(source["profiles"], Profile, true);
	        this.ui = this.convertValues(source["ui"], UIState);
	    }
	
		convertValues(a: any, classs: any, asMap: boolean = false): any {
		    if (!a) {
		        return a;
		    }
		    if (a.slice && a.map) {
		        return (a as any[]).map(elem => this.convertValues(elem, classs));
		    } else if ("object" === typeof a) {
		        if (asMap) {
		            for (const key of Object.keys(a)) {
		                a[key] = new classs(a[key]);
		            }
		            return a;
		        }
		        return new classs(a);
		    }
		    return a;
		}
	}

}

export namespace models {
	
	export class BucketInfo {
	    name: string;
	    // Go type: time
	    creation_date?: any;
	    date_str: string;
	
	    static createFrom(source: any = {}) {
	        return new BucketInfo(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.name = source["name"];
	        this.creation_date = this.convertValues(source["creation_date"], null);
	        this.date_str = source["date_str"];
	    }
	
		convertValues(a: any, classs: any, asMap: boolean = false): any {
		    if (!a) {
		        return a;
		    }
		    if (a.slice && a.map) {
		        return (a as any[]).map(elem => this.convertValues(elem, classs));
		    } else if ("object" === typeof a) {
		        if (asMap) {
		            for (const key of Object.keys(a)) {
		                a[key] = new classs(a[key]);
		            }
		            return a;
		        }
		        return new classs(a);
		    }
		    return a;
		}
	}
	export class FolderStats {
	    total_size: number;
	    file_count: number;
	    in_progress: boolean;
	
	    static createFrom(source: any = {}) {
	        return new FolderStats(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.total_size = source["total_size"];
	        this.file_count = source["file_count"];
	        this.in_progress = source["in_progress"];
	    }
	}
	export class Item {
	    name: string;
	    key: string;
	    type: string;
	    size: number;
	    // Go type: time
	    last_modified?: any;
	    date_str: string;
	    icon: string;
	    ext: string;
	
	    static createFrom(source: any = {}) {
	        return new Item(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.name = source["name"];
	        this.key = source["key"];
	        this.type = source["type"];
	        this.size = source["size"];
	        this.last_modified = this.convertValues(source["last_modified"], null);
	        this.date_str = source["date_str"];
	        this.icon = source["icon"];
	        this.ext = source["ext"];
	    }
	
		convertValues(a: any, classs: any, asMap: boolean = false): any {
		    if (!a) {
		        return a;
		    }
		    if (a.slice && a.map) {
		        return (a as any[]).map(elem => this.convertValues(elem, classs));
		    } else if ("object" === typeof a) {
		        if (asMap) {
		            for (const key of Object.keys(a)) {
		                a[key] = new classs(a[key]);
		            }
		            return a;
		        }
		        return new classs(a);
		    }
		    return a;
		}
	}
	export class PreviewResult {
	    kind: string;
	    content_type: string;
	    size: number;
	    message?: string;
	    text?: string;
	    truncated?: boolean;
	    data_url?: string;
	
	    static createFrom(source: any = {}) {
	        return new PreviewResult(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.kind = source["kind"];
	        this.content_type = source["content_type"];
	        this.size = source["size"];
	        this.message = source["message"];
	        this.text = source["text"];
	        this.truncated = source["truncated"];
	        this.data_url = source["data_url"];
	    }
	}
	export class TaskInfo {
	    id: string;
	    label: string;
	    detail: string;
	    status: string;
	    progress: number;
	    bytes_done: number;
	    bytes_total: number;
	    speed: number;
	    eta: number;
	
	    static createFrom(source: any = {}) {
	        return new TaskInfo(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.id = source["id"];
	        this.label = source["label"];
	        this.detail = source["detail"];
	        this.status = source["status"];
	        this.progress = source["progress"];
	        this.bytes_done = source["bytes_done"];
	        this.bytes_total = source["bytes_total"];
	        this.speed = source["speed"];
	        this.eta = source["eta"];
	    }
	}

}

